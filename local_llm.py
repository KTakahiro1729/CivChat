"""Optional local-LLM auto-answers for creation-gate candidate proposals.

Opt-in only (run.py advance/resume --llm-propose). When enabled, requests at
the propose stage of a creation gate are answered by a local llama.cpp model
and published through the ordinary batch-propose path
(batch_creation.propose), so engine validation, origin verification and
candidate freezing are exactly the usual ones. Compile-stage answers
(batch-answer), interpretation and generalization are never handled here;
they stay with the upper model / human. Without the flag nothing changes:
requests simply wait at the gate as before.

Configuration (CLI argument wins over environment, which wins over the
default):
  --llm-source / CIVCHAT_LLM_SOURCE    'local' (default) or 'gemini'
  --llm-model / CIVCHAT_LLM_MODEL      GGUF model path (local source);
                                       Gemini model id (gemini source)
  --llm-server / CIVCHAT_LLAMA_SERVER  llama-server binary path
  CIVCHAT_LLM_PORT (default 18123), CIVCHAT_LLM_THREADS (default 2),
  CIVCHAT_LLM_CONTEXT (default 8192)

A missing model or server binary is a hard error with a clear message.
There is no silent fallback to an upper model: the flag either answers
locally or the run stops.

The 'gemini' source answers through the custom.gemini connector helper
(~/workspace/custom-connectors/custom.gemini/bin/gemini.py) instead of a
local llama.cpp server. Only simulation state is sent. Every call is
recorded (model id, full prompt and response, seconds, usageMetadata) in
llm_propose_log.jsonl inside the run directory. A failed call is retried
once by generate(); after that the request falls back to no-idea rows,
so a Gemini outage never stops the run. A local-source communication
failure is different: it is recorded as a residual and stops the run
instead of falling back (see auto_propose). Gemini responses pass through normalize_candidates() in
generate() (Gemini path only): mixed-form no-idea candidates are
rewritten to the canonical {"no_idea": reason} form before engine
validation, and placeholder-only ones are rejected.
"""
import json, os, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path
import batch_creation, evolution, residuals
import innovation_selection as selection

DEFAULT_MODEL = Path('~/workspace/downloads/llama-cpp/Qwen3-1.7B-Q8_0.gguf').expanduser()
DEFAULT_SERVER = Path('~/workspace/downloads/llama-cpp/llama-bin/llama-b13304/llama-server').expanduser()
ATTEMPTS = 2

CAND_SCHEMA = {
    "type": "array", "minItems": 3, "maxItems": 3,
    "items": {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "idea": {"type": "string"},
            "circumstances": {"type": "string"},
            "no_idea": {"type": "string"},
        },
    },
}


GEMINI_HELPER = Path('~/workspace/custom-connectors/custom.gemini/bin/gemini.py').expanduser()
DEFAULT_GEMINI_MODEL = 'gemini-3.1-flash-lite'


def resolve_config(model=None, server=None, source=None):
    """Resolve model/server paths and runtime knobs (argument > env > default)."""
    source = (source or os.environ.get('CIVCHAT_LLM_SOURCE') or 'local').lower()
    if source not in ('local', 'gemini', 'gemini-api'):
        raise ValueError(f"unknown --llm-source: {source} (expected 'local' or 'gemini')")
    return dict(
        source=source,
        model=Path(model or os.environ.get('CIVCHAT_LLM_MODEL') or DEFAULT_MODEL).expanduser(),
        server=Path(server or os.environ.get('CIVCHAT_LLAMA_SERVER') or DEFAULT_SERVER).expanduser(),
        gemini_model=(model or os.environ.get('CIVCHAT_GEMINI_MODEL') or DEFAULT_GEMINI_MODEL),
        gemini_helper=Path(os.environ.get('CIVCHAT_GEMINI_HELPER') or GEMINI_HELPER).expanduser(),
        port=int(os.environ.get('CIVCHAT_LLM_PORT', '18123')),
        threads=int(os.environ.get('CIVCHAT_LLM_THREADS', '2')),
        context=int(os.environ.get('CIVCHAT_LLM_CONTEXT', '8192')),
    )


def check_available(cfg):
    """Fail fast and clearly when the configured propose source is absent."""
    if cfg.get('source') == 'gemini-api':
        if not os.environ.get('GEMINI_API_KEY'):
            raise ValueError('GEMINI_API_KEY is not set (the gemini-api propose '
                             'source reads the key from that environment variable)')
        return
    if cfg.get('source') == 'gemini':
        if not cfg['gemini_helper'].is_file():
            raise ValueError(f"gemini helper not found: {cfg['gemini_helper']} "
                             "(set CIVCHAT_GEMINI_HELPER, or drop --llm-propose)")
        return
    if not cfg['model'].is_file():
        raise ValueError(f"local LLM model not found: {cfg['model']} "
                         "(set --llm-model or CIVCHAT_LLM_MODEL, or drop --llm-propose)")
    if not cfg['server'].is_file():
        raise ValueError(f"llama-server not found: {cfg['server']} "
                         "(set --llm-server or CIVCHAT_LLAMA_SERVER, or drop --llm-propose)")


class Server:
    """One llama-server process, started on demand and always stopped."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.base = f"http://127.0.0.1:{cfg['port']}"
        self.proc = None

    def _health_status(self):
        try:
            with urllib.request.urlopen(self.base + '/health', timeout=2) as r:
                return r.status
        except Exception:
            return None

    def _verify_identity(self):
        """True if the answering server reports this run's model.

        llama-server exposes /props with the loaded model path. A server
        that answers /health but reports a different model (or another
        program's 404) is not the server started here (E-12).
        Returns None when no model identity can be read at all.
        """
        for route in ('/props', '/v1/models'):
            try:
                with urllib.request.urlopen(self.base + route, timeout=2) as r:
                    if r.status != 200:
                        continue
                    data = json.load(r)
            except Exception:
                continue
            reported = None
            if isinstance(data, dict):
                reported = data.get('model_path') or data.get('model_alias') or data.get('model')
                rows = data.get('data')
                if reported is None and isinstance(rows, list) and rows and isinstance(rows[0], dict):
                    reported = rows[0].get('id') or rows[0].get('model')
            if reported is None:
                continue
            return Path(str(reported)).name == Path(str(self.cfg['model'])).name
        return None

    def __enter__(self):
        cfg = self.cfg
        if self._health_status() == 200:
            raise ValueError(f"port {cfg['port']} is already serving /health; "
                             "refusing to treat another server as the local LLM "
                             "(set CIVCHAT_LLM_PORT to a free port)")
        self.proc = subprocess.Popen(
            [str(cfg['server']), '-m', str(cfg['model']), '--port', str(cfg['port']),
             '-c', str(cfg['context']), '-t', str(cfg['threads']), '--log-disable'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self._wait_health()
        except BaseException:
            self.stop()
            raise
        return self

    def __exit__(self, *exc):
        self.stop()

    def stop(self):
        if self.proc is None:
            return
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()
        self.proc = None

    def _wait_health(self, timeout=180):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                raise ValueError(f"llama-server exited early (rc={self.proc.returncode}); "
                                 f"model={self.cfg['model']}")
            if self._health_status() == 200:
                # A 200 alone does not prove the responder is the server
                # started here: another server may already own the fixed
                # port. Only a verified model identity counts (E-12).
                if self._verify_identity():
                    return
                raise ValueError(f"a server on port {self.cfg['port']} answered /health "
                                 "but does not report the configured model; "
                                 "refusing to treat it as the local LLM")
            time.sleep(1)
        raise ValueError(f"llama-server did not become healthy on port {self.cfg['port']}")

    def chat(self, messages, schema=None, max_tokens=650, temperature=0.8):
        body = {"messages": messages, "max_tokens": max_tokens,
                "temperature": temperature,
                "chat_template_kwargs": {"enable_thinking": False}}
        if schema is not None:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "out", "schema": schema, "strict": False}}
        req = urllib.request.Request(self.base + '/v1/chat/completions',
                                     data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            d = json.load(r)
        return d["choices"][0]["message"]["content"]


class GeminiBackend:
    """Propose source backed by the custom.gemini connector helper.

    chat() runs one helper subprocess per call and returns the reply text.
    The propose prompt already demands JSON-only output; a code fence
    around the JSON is stripped. Every call (success or failure) is
    appended to self.records and, when log_path is set, to that JSONL
    file, so the experiment keeps the model id, the full prompt and
    response, the elapsed seconds and the API usageMetadata per gate.
    Failures raise, leaving retry/fallback to generate().
    """

    def __init__(self, cfg, log_path=None):
        self.cfg = cfg
        self.model = cfg['gemini_model']
        self.log_path = Path(log_path) if log_path else None
        self.records = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def _record(self, rec):
        self.records.append(rec)
        if self.log_path is not None:
            with open(self.log_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')

    def chat(self, messages, schema=None, max_tokens=2048, temperature=0.8):
        prompt = '\n\n'.join(m.get('content', '') for m in messages)
        t0 = time.time()
        rec = dict(source='gemini', model=self.model, prompt=prompt)
        try:
            proc = subprocess.run(
                [sys.executable, str(self.cfg['gemini_helper']), 'generate',
                 '--model', self.model, '--prompt', prompt,
                 '--max-tokens', str(max_tokens)],
                capture_output=True, text=True, timeout=300)
            out = json.loads(proc.stdout)
            rec['status'] = out.get('status')
            rec['usage'] = out.get('usageMetadata')
            rec['response'] = out.get('text')
            if out.get('status') != 200 or out.get('text') is None:
                raise ValueError(f"gemini generate failed: status={out.get('status')} "
                                 f"error={out.get('error')}")
            text = out['text'].strip()
            if text.startswith('```'):
                text = text.strip('`')
                if text.startswith('json'):
                    text = text[4:]
                text = text.strip()
            return text
        except Exception as e:
            rec.setdefault('error', f'{type(e).__name__}: {e}')
            raise
        finally:
            rec['seconds'] = round(time.time() - t0, 3)
            self._record(rec)



class GeminiApiBackend:
    """Propose/compile source calling the Gemini Developer API directly.

    Used inside GitHub Actions, where the custom.gemini connector helper
    (and its registered credential) is not available. The key is read
    from the GEMINI_API_KEY environment variable (a repository secret)
    and is never logged. The request shape mirrors the connector
    helper: POST /v1beta/models/{model}:generateContent with the
    x-goog-api-key header and no generationConfig beyond
    maxOutputTokens, so the sampling behaviour matches the helper path
    used by the earlier emergence runs. Every call is recorded like
    GeminiBackend records it. HTTP failures raise; in particular a 429
    (quota) is never turned into substitute material by the callers of
    this backend (see auto_propose).
    """

    BASE = 'https://generativelanguage.googleapis.com'

    def __init__(self, cfg, log_path=None):
        self.cfg = cfg
        self.model = cfg['gemini_model']
        self.log_path = Path(log_path) if log_path else None
        self.records = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def _record(self, rec):
        self.records.append(rec)
        if self.log_path is not None:
            with open(self.log_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')

    def chat(self, messages, schema=None, max_tokens=2048, temperature=0.8):
        prompt = '\n\n'.join(m.get('content', '') for m in messages)
        t0 = time.time()
        rec = dict(source='gemini-api', model=self.model, prompt=prompt)
        try:
            body = {"contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"maxOutputTokens": max_tokens}}
            req = urllib.request.Request(
                f"{self.BASE}/v1beta/models/{self.model}:generateContent",
                data=json.dumps(body).encode('utf-8'),
                headers={"Content-Type": "application/json",
                         "x-goog-api-key": os.environ['GEMINI_API_KEY']},
                method='POST')
            opener = urllib.request.build_opener(_NoRedirect())
            try:
                with opener.open(req, timeout=300) as r:
                    payload = json.loads(r.read().decode('utf-8'))
                    rec['status'] = r.status
            except urllib.error.HTTPError as e:
                rec['status'] = e.code
                detail = e.read().decode('utf-8', 'replace')[:500]
                raise ValueError(
                    f'gemini-api generate failed: status={e.code} {detail}')
            rec['usage'] = payload.get('usageMetadata')
            texts = []
            for candidate in payload.get('candidates', []):
                for part in candidate.get('content', {}).get('parts', []):
                    if 'text' in part:
                        texts.append(part['text'])
            text = ''.join(texts).strip()
            rec['response'] = text
            if not text:
                raise ValueError('gemini-api generate returned no text')
            if text.startswith('```'):
                text = text.strip('`')
                if text.startswith('json'):
                    text = text[4:]
                text = text.strip()
            return text
        except Exception as e:
            rec.setdefault('error', f'{type(e).__name__}: {e}')
            raise
        finally:
            rec['seconds'] = round(time.time() - t0, 3)
            self._record(rec)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError('redirect refused, verify the endpoint')


def summarize_material(m):
    kind = m.get("kind")
    v = m.get("value") or {}
    if not isinstance(v, dict):
        return f"- ({kind}) {v}"
    if kind == "belief":
        return f"- (belief) {v.get('claim', '')}"
    if kind == "contact":
        return f"- (contact) occupation:{v.get('occupation', '?')} relationship:{v.get('relationship', '?')}"
    if kind == "affect":
        ctx = v.get("context") or {}
        return (f"- (affect) emotion:{v.get('emotion', '')} intensity:{v.get('intensity', '')} "
                f"scene:{ctx.get('kind', '')}/{ctx.get('activity', '')} place:{v.get('location', '')}")
    if kind == "object":
        return f"- (object) {v.get('topic', '')}"
    if kind == "memory":
        return f"- (memory) period:{v.get('period', '')} activity:{v.get('activity', '')} reward:{v.get('reward', '')}"
    if kind == "life_memory":
        return (f"- (life_memory) period:{v.get('period', '')} kind:{v.get('kind', '')} "
                f"peer:{v.get('peer', '')} goal:{v.get('goal', '')}")
    return f"- ({kind}) {json.dumps(v, ensure_ascii=False)[:160]}"


def request_row(q):
    """The prompt input for one request, mirroring tools/emergence_batch/dump_requests.py."""
    v = q['view']
    top = lambda d, n=5: {k: round(x, 2) for k, x in sorted(d.items(), key=lambda t: -t[1])[:n]}
    return dict(id=q['id'], name=v['name'], age=v.get('age'), job=v.get('occupation'),
                loc=v['location'], cash=v['cash'], goal=v.get('life', {}).get('goal'),
                skills=top(v.get('skills', {}), 4),
                engine_materials=v['engine_materials']['items'],
                instructions=selection.PROPOSE)


def propose_prompt(row, gemini=False):
    mats = "\n".join(summarize_material(m) for m in row.get("engine_materials", []))
    prof = (f"name:{row.get('name')} age:{row.get('age')} job:{row.get('job')} loc:{row.get('loc')} "
            f"cash:{row.get('cash')} goal:{row.get('goal')}")
    skills = row.get("skills") or {}
    if skills:
        prof += " skills:" + ",".join(f"{k}={v}" for k, v in skills.items())
    template = """You are a resident living in a future-mining civilization simulation. Think of ideas as this person.

[Person] __PROF__

[Materials randomly drawn from this person's experience and knowledge]
__MATS__

[Instructions] __INSTR__

Starting from the accidental combination of the materials, list exactly 3 idea candidates this person might come up with, in Japanese.
The first candidate must be the one the person is most likely to try. The other two are exploratory; do not rank them by quality.
Trivial ideas, ideas likely to fail, and having no idea are all acceptable. A no-idea candidate must have the form {"no_idea": "reason"}.
Do not decide implementation rules or success/failure yet.

Output only a JSON array of this form (no commentary):
[{"name": "short name of the idea", "idea": "what the idea is", "circumstances": "the situation or trigger that led to it"}, ...]
__NOIDEA_FORM__
Write the field VALUES in Japanese."""
    # Gemini blends the normal schema with the prose no_idea form (mixed
    # forms A/B), so on that path only, embed the canonical no_idea form
    # as an element of the example array itself instead of leaving it in
    # prose. The local path keeps the previous prompt unchanged.
    noidea_form = ''
    if gemini:
        noidea_form = ('A no-idea candidate is an array element of exactly this form: {"no_idea": "reason"} '
                       '(for example: [{"name": "...", "idea": "...", "circumstances": "..."}, '
                       '{"name": "...", "idea": "...", "circumstances": "..."}, {"no_idea": "reason"}]). '
                       'Never write "no_idea" as the "name" value of a normal candidate; '
                       'a no-idea candidate has the single key "no_idea" and no other keys.')
    user = (template.replace("__PROF__", prof)
                    .replace("__MATS__", mats)
                    .replace("__INSTR__", row.get("instructions", ""))
                    .replace("__NOIDEA_FORM__", noidea_form))
    return [{"role": "user", "content": user}]


def targets(w):
    """Split the gate's selection-enabled pending requests into (todo, frozen).

    todo:   propose-stage requests (no candidate selection yet) to generate for.
    frozen: {id: candidates} for requests whose selection is already frozen;
            batch_creation.propose requires them to be resubmitted unchanged.
    """
    todo, frozen = [], {}
    for q in w['requests']:
        if q['status'] not in ('pending', 'ready_semantic') or not selection.active(q):
            continue
        if selection.selected(q):
            frozen[q['id']] = q['candidate_selection']['candidates']
        else:
            todo.append(q)
    return todo, frozen


# Placeholder values Gemini emits in the idea slot of a mixed-form
# no-idea candidate (analysis 2026-12-16 §3.3). They carry no reason, so a
# candidate built on one cannot be salvaged from that field.
DEGENERATE_NO_IDEA = frozenset({'null', 'no_idea', 'なし', '考えなし'})


def _degenerate(text):
    return isinstance(text, str) and text.strip().lower() in DEGENERATE_NO_IDEA


def normalize_candidates(rows):
    """Rewrite Gemini's mixed-form no-idea candidates to the canonical form.

    Gemini blends the two prompt schemas and emits
    {"name": "no_idea", "reason": ...} (mixed form A, rejected by the
    engine) or {"name": "no_idea", "idea": ..., "circumstances": ...}
    (mixed form B, accepted but with placeholder idea text). Both are
    rewritten to {"no_idea": reason}, taking the first usable reason text
    from reason / idea / circumstances. A mixed candidate whose fields are
    all degenerate placeholders raises ValueError, so generate() retries
    and finally falls back instead of publishing a meaningless candidate.
    Canonical {"no_idea": ...} rows and normal candidates pass through
    unchanged. Engine validation (innovation_selection.validate_candidates)
    is untouched: normalization lives here, in the submitting adapter, and
    generate() applies it only on the Gemini path, so the local source's
    behavior is unchanged.
    """
    out = []
    for row in rows:
        if not isinstance(row, dict) or row.get('name') != 'no_idea' or set(row) == {'no_idea'}:
            out.append(row)
            continue
        reason = None
        for key in ('reason', 'idea', 'circumstances'):
            v = row.get(key)
            if isinstance(v, str) and v.strip() and not _degenerate(v):
                reason = v
                break
        if reason is None:
            raise ValueError('no_idea candidate without a usable reason')
        out.append({'no_idea': reason})
    return out


def fallback_rows(err):
    """Distinct no-idea rows, so a failed generation never blocks the batch."""
    return [{"no_idea": f"generation failed ({err}); no idea came together from the materials"},
            {"no_idea": f"generation failed ({err}); decided to watch and wait this season"},
            {"no_idea": f"generation failed ({err}); prioritized other errands"}]


def generate(server, row, failures=None, errors=None):
    """Generate and engine-validate 3 candidates; None after ATTEMPTS failures.

    Communication failures from server.chat are collected in errors (when
    given) instead of being silently swallowed, so the caller can record
    why generation failed (E-13).
    """
    gemini = isinstance(server, (GeminiBackend, GeminiApiBackend))
    for _ in range(ATTEMPTS):
        try:
            text = server.chat(propose_prompt(row, gemini=gemini), schema=CAND_SCHEMA)
        except Exception as exc:
            if errors is not None:
                errors.append(f'{type(exc).__name__}: {exc}')
            continue
        content = text
        try:
            content = json.loads(text)
            rows = content
            if gemini:
                rows = normalize_candidates(rows)
            selection.validate_candidates(rows)
            return rows
        except Exception as exc:
            if failures is not None:
                failures.append({'content': content, 'error': str(exc)})
    return None


def auto_propose(root, w, p, cfg):
    """Answer every propose-stage request at the current creation gate locally.

    Returns dict(result, stats, model) after publishing through
    batch_creation.propose, or None when there is nothing this flag may
    answer (no current gate, an outstanding implementation, or no
    propose-stage requests) — in which case the world is left untouched.
    """
    if not w.get('request') or evolution.outstanding(w):
        return None
    todo, frozen = targets(w)
    if not todo:
        return None
    check_available(cfg)
    if cfg.get('source') == 'gemini-api':
        backend = GeminiApiBackend(cfg, log_path=Path(root) / 'llm_propose_log.jsonl')
        label = cfg['gemini_model']
    elif cfg.get('source') == 'gemini':
        backend = GeminiBackend(cfg, log_path=Path(root) / 'llm_propose_log.jsonl')
        label = cfg['gemini_model']
    else:
        backend = Server(cfg)
        label = cfg['model'].name
    stats = []
    generated = {}
    with backend as server:
        for q in todo:
            t0 = time.time()
            seen = len(getattr(server, 'records', []))
            failed = []
            comm_errors = []
            rows = generate(server, request_row(q), failures=failed, errors=comm_errors)
            for f in failed:
                residuals.append(w, site='validation', kind='validation_failed',
                                 ref={'request_id': q['id']},
                                 reason=f['error'], payload=f['content'])
            if rows is None and comm_errors and cfg.get('source') != 'gemini':
                # The gemini-api source takes this branch too: a transport
                # or quota failure stops the segment instead of publishing
                # substitute no-idea candidates. Only the local connector
                # helper path ('gemini') keeps its documented fallback.
                # Local source: the module contract is that a failed call
                # stops the run instead of silently substituting material.
                # Record the communication failure durably (the in-memory
                # world is discarded when the run stops) and stop, rather
                # than publishing no-idea candidates that make a transport
                # failure look like the resident having no idea (E-13).
                # The Gemini source keeps its documented fallback; its
                # backend already logs every call, failures included.
                entries = [residuals.append(w, site='llm_propose',
                                            kind='generation_failed',
                                            ref={'request_id': q['id']},
                                            reason=err, payload=err)
                           for err in comm_errors]
                residuals.record_failed_batch(root, entries)
                raise RuntimeError(
                    f"local LLM communication failed for request {q['id']}: "
                    f"{comm_errors[-1]}")
            fallback = rows is None
            if fallback:
                rows = fallback_rows('no valid candidates from the propose source')
            generated[q['id']] = rows
            row_stat = dict(id=q['id'], seconds=round(time.time() - t0, 2), fallback=fallback)
            calls = getattr(server, 'records', [])[seen:]
            if calls:
                usage = {}
                for c in calls:
                    for k, v in (c.get('usage') or {}).items():
                        if isinstance(v, (int, float)):
                            usage[k] = usage.get(k, 0) + v
                row_stat['attempts'] = len(calls)
                row_stat['usage'] = usage
            stats.append(row_stat)
            print(f"llm-propose {q['id']}: {row_stat['seconds']}s "
                  f"{'FALLBACK' if fallback else 'ok'}", file=sys.stderr, flush=True)
    result = batch_creation.propose(root, w, p, frozen | generated)
    return dict(result=result, stats=stats, model=label)
