import { useCallback, useEffect, useState } from "react";
import { ApiError, apiGet, apiPost, apiPut } from "../../api/client";
import { ActivitySection, BackupSection, CleanupSection, UsageSection } from "./Maintenance";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { Health, SmokeResult } from "../../types/api";
import type { Purged, SettingsUpdate, SettingsView } from "../../types/practice";
import { useSpeech, useVoices } from "../practice/useSpeech";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";

const STATUS_LABEL: Record<string, string> = {
  ok: "Ready",
  warn: "Check",
  fail: "Not ready",
  not_configured: "Not set up yet",
};

const GATEWAY_LABEL: Record<Health["gateway_mode"], string> = {
  mock: "mock (no model calls)",
  sdk: "Claude Agent SDK",
  api: "model API",
};

/** Where model calls go, in words. Set in backend/.env; never shows a key. */
function ModelAccess({ settings }: { settings: SettingsView }) {
  const p = settings.provider;
  if (p.kind === "mock") {
    return (
      <p>
        Mock mode: no model is called and all feedback is labelled sample data. To use real models, set{" "}
        <code>ARTICULAITE_GATEWAY_MODE</code> in <code>backend/.env</code> to <code>sdk</code> (your Claude plan sign-in)
        or <code>api</code> (a model API of your choice) and restart.
      </p>
    );
  }
  if (p.kind === "claude_agent_sdk") {
    return (
      <p>
        This app runs on your own Claude plan sign-in through the Claude Agent SDK. It never asks for or stores Claude
        credentials. Practice calls count toward your plan&apos;s usage limits.
      </p>
    );
  }
  return (
    <p>
      Model calls go to the <strong>{p.label}</strong> at <strong>{p.host}</strong> with model{" "}
      <strong>{p.model ?? "not set"}</strong>. The key, if one is needed, stays in your <code>backend/.env</code> file or
      environment: the app never stores it, shows it or sends it to this page. Calls are billed by your provider.
    </p>
  );
}

export function SettingsPage() {
  const [health, setHealth] = useState<Health | null>(null);
  const [settings, setSettings] = useState<SettingsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [smoke, setSmoke] = useState<SmokeResult | null>(null);
  const [smokeBusy, setSmokeBusy] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [sessionCap, setSessionCap] = useState("");
  const [dailyCap, setDailyCap] = useState("");
  const [retention, setRetention] = useState("");
  const voices = useVoices();
  const speech = useSpeech();

  const adopt = useCallback((s: SettingsView) => {
    setSettings(s);
    setSessionCap(String(s.usage_caps.session_usd_estimate));
    setDailyCap(String(s.usage_caps.daily_usd_estimate));
    setRetention(s.audio_retention_days === null ? "" : String(s.audio_retention_days));
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [h, s] = await Promise.all([apiGet<Health>("/health"), apiGet<SettingsView>("/settings")]);
      setHealth(h);
      adopt(s);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The local backend is not reachable. Is `make dev` running?");
    }
  }, [adopt]);

  useEffect(() => {
    void load();
  }, [load]);

  async function save(update: SettingsUpdate, done: string) {
    setSaving(true);
    setSaved(null);
    setError(null);
    try {
      adopt(await apiPut<SettingsView>("/settings", update));
      setSaved(done);
      if ("stt_model" in update) setHealth(await apiGet<Health>("/health"));
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not save the setting.");
    } finally {
      setSaving(false);
    }
  }

  async function purge() {
    setError(null);
    try {
      const out = await apiPost<Purged>("/data/purge", { confirm: "DELETE ALL" });
      setSaved(
        `Deleted ${out.deleted_sessions} session(s), ${out.deleted_recordings} recording(s), ` +
          `${out.deleted_plans} interview plan(s), ${out.deleted_facts} fact(s), ${out.deleted_stories} story(ies), ` +
          `${out.deleted_sources} source(s) and ${out.deleted_goals} goal(s).`,
      );
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not delete the practice data.");
    }
  }

  async function runSmoke() {
    setSmokeBusy(true);
    setSmoke(null);
    try {
      setSmoke(await apiPost<SmokeResult>("/agent/smoke"));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Smoke test failed.");
    } finally {
      setSmokeBusy(false);
    }
  }

  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Settings</h1>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}

      <h2>System health</h2>
      {!health && !error && <p aria-live="polite">Checking…</p>}
      {health && (
        <>
          <p>
            Overall: <strong>{STATUS_LABEL[health.status]}</strong> · Agent gateway:{" "}
            <strong>{GATEWAY_LABEL[health.gateway_mode]}</strong>
            {health.gateway_mode === "sdk" &&
              ` · SDK ${health.versions.sdk ?? "unknown"} / Claude Code ${health.versions.cli ?? "unknown"}`}
          </p>
          <table className="checks">
            <caption className="sr-only">Readiness checks</caption>
            <thead>
              <tr>
                <th scope="col">Check</th>
                <th scope="col">Status</th>
                <th scope="col">Detail</th>
              </tr>
            </thead>
            <tbody>
              {health.checks.map((c) => (
                <tr key={c.name}>
                  <td>{c.name.replaceAll("_", " ")}</td>
                  <td>
                    <span className={`badge badge-${c.status}`}>{STATUS_LABEL[c.status]}</span>
                  </td>
                  <td>{c.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <Button type="button" onClick={() => void load()}>
            Re-check
          </Button>
        </>
      )}

      {settings && (
        <>
          <h2>Model access</h2>
          <ModelAccess settings={settings} />
          <p aria-live="polite" className={saved ? "notice" : "sr-only"}>
            {saved ?? ""}
          </p>

          <h2>What leaves this computer</h2>
          <p>
            Recordings, speech recognition, delivery measurements and the natural question voice stay on this
            computer. Audio is never sent. To
            judge and coach an answer, the app sends the model the question, the rubric, the transcript text (your
            corrected version if you edited it) and the numeric measurements such as pace and pauses.
          </p>
          <p>Depending on what you use, it also sends:</p>
          <ul>
            <li>for a presentation rehearsal, the title, purpose, audience, outline and slide text you typed;</li>
            <li>
              in the Articulation trainer, the prompt (one you typed, or one from the app&rsquo;s deck) and the answer
              structure you chose, with each round&rsquo;s answer and that round&rsquo;s time limit; the focus for each
              round, the word counts and whether a round met its focus are worked out here and never sent;
            </li>
            <li>your confirmed facts, only while sharing is turned on in Profile and stories;</li>
            <li>
              a pasted job description, only for an interview plan where you ticked “Also ask the model to read the job
              description”;
            </li>
            <li>
              the role you typed for an interview plan, when the interviewer has to write a question the question
              bank does not have;
            </li>
            <li>
              short excerpts from Knowledge base sources you approved, each with its source’s title, to check a
              technical answer: at most 6 excerpts per answer, and never from a source you have not approved;
            </li>
            <li>
              your usual delivery values, a few numbers worked out from your earlier spoken answers, with the
              measurements of a spoken answer;
            </li>
            <li>
              the note you write when you dispute a score, sent with that answer when it is scored again: to the
              judge of the criterion you questioned, or to every judge if you questioned the overall result;
            </li>
            <li>
              for a question you wrote in Your topics, the question, what a strong answer covers, the common mistakes
              you listed and the topic&rsquo;s name, when you practise it, like any built-in question; your notes on a
              topic are never sent;
            </li>
            <li>rubric wording you edited in the Rubric studio, once you publish it and use it for scoring;</li>
            <li>for a calibration run with real judges, the app&rsquo;s built-in sample answers only, never yours.</li>
          </ul>
          <p>
            {settings.provider.kind === "claude_agent_sdk" &&
              "Anthropic handles what is sent under the terms of your Claude plan; this app cannot delete copies held there."}
            {(settings.provider.kind === "anthropic" || settings.provider.kind === "openai_compatible") &&
              `Everything above goes to ${settings.provider.host ?? "your model provider"}, which handles it under its own terms; this app cannot delete copies held there.`}
            {" "}In mock mode nothing is sent.
          </p>

          <h2>Usage caps</h2>
          <p className="muted">
            {settings.usage_caps.note} A warning appears at {Math.round(settings.usage_caps.warn_fraction * 100)}%.
          </p>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void save(
                { session_usage_cap_usd: Number(sessionCap), daily_usage_cap_usd: Number(dailyCap) },
                "Usage caps saved. They apply to new sessions.",
              );
            }}
          >
            <label>
              Per session (estimated US dollars)
              <Input
                type="number"
                min={0.25}
                max={50}
                step={0.25}
                required
                value={sessionCap}
                onChange={(e) => setSessionCap(e.target.value)}
              />
            </label>
            <label>
              Per day (estimated US dollars)
              <Input
                type="number"
                min={0.5}
                max={200}
                step={0.5}
                required
                value={dailyCap}
                onChange={(e) => setDailyCap(e.target.value)}
              />
            </label>
            <div>
              <Button type="submit" disabled={saving}>
                Save usage caps
              </Button>
            </div>
          </form>

          <h2>Speech recognition</h2>
          <p className="muted">
            Runs on this computer. Larger models are more accurate and slower. After choosing a different model, run{" "}
            <code>make models</code> once in Terminal to download it.
          </p>
          <label className="stack">
            Model
            <NativeSelect
              value={settings.speech.model}
              disabled={saving || settings.speech.provider !== "faster_whisper"}
              onChange={(e) =>
                void save(
                  { stt_model: e.target.value as SettingsUpdate["stt_model"] },
                  `Speech model set to ${e.target.value}. Run make models if it is not downloaded yet.`,
                )
              }
            >
              {settings.speech.models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </NativeSelect>
          </label>
          {settings.speech.provider !== "faster_whisper" && (
            <p className="notice" role="note">
              The test speech provider is active, so transcripts are sample text.
            </p>
          )}

          <h2>Hands-free conversation</h2>
          <p className="muted">
            Each question is read aloud, the microphone opens by itself, and your answer ends when you pause. The next
            question or follow-up comes right away. You can still stop or cancel at any time, and you can turn this on
            or off in a session. Recordings stay on this computer either way.
          </p>
          <div className="stack">
            <label className="check">
              <Input
                type="checkbox"
                checked={settings.playback.hands_free}
                disabled={saving}
                onChange={(e) =>
                  void save(
                    { hands_free: e.target.checked },
                    e.target.checked ? "Hands-free conversation is on." : "Hands-free conversation is off.",
                  )
                }
              />
              Use hands-free conversation
            </label>
            <label>
              End my answer after a pause of
              <NativeSelect
                value={String(settings.playback.hands_free_pause_s)}
                disabled={saving}
                onChange={(e) => void save({ hands_free_pause_s: Number(e.target.value) }, "Pause length saved.")}
              >
                {[...new Set([2, 3, 4, 5, 6, settings.playback.hands_free_pause_s])]
                  .sort((a, b) => a - b)
                  .map((s) => (
                  <option key={s} value={String(s)}>
                    {s} seconds
                  </option>
                ))}
              </NativeSelect>
            </label>
          </div>

          <h2>Question playback</h2>
          <p className="muted">
            {settings.playback.engine === "local"
              ? "Questions are read by a natural voice made on this computer. Nothing is sent anywhere."
              : "Questions are read with this browser's built-in voices."}{" "}
            Recording stays off until the question has finished or you stop it.
          </p>
          <div className="stack">
            <label className="check">
              <Input
                type="checkbox"
                checked={settings.playback.auto_read_questions}
                disabled={saving}
                onChange={(e) =>
                  void save(
                    { auto_read_questions: e.target.checked },
                    e.target.checked ? "New questions will be read aloud." : "Questions are read only when you ask.",
                  )
                }
              />
              Read each new question aloud automatically
            </label>
            <label>
              Read questions with
              <NativeSelect
                value={settings.playback.voice_engine}
                disabled={saving}
                onChange={(e) =>
                  void save(
                    { voice_engine: e.target.value as "auto" | "browser" | "local" },
                    "Question voice saved.",
                  )
                }
              >
                <option value="auto">The natural voice when it is downloaded (recommended)</option>
                <option value="local">The natural voice</option>
                <option value="browser">This browser&apos;s built-in voices</option>
              </NativeSelect>
            </label>
            {!settings.playback.natural_installed && settings.playback.voice_engine !== "browser" && (
              <p className="muted" role="note">
                The natural voice is not downloaded yet. To get it (about 350 MB, once), run <code>make voices</code> in
                Terminal in the app folder, then restart the app.
              </p>
            )}
            {settings.playback.engine === "local" ? (
              <label>
                Voice
                <NativeSelect
                  value={settings.playback.natural_voice}
                  disabled={saving}
                  onChange={(e) => void save({ tts_kokoro_voice: e.target.value }, "Voice saved.")}
                >
                  {settings.playback.natural_voices.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label}
                    </option>
                  ))}
                </NativeSelect>
              </label>
            ) : (
              <label>
                Voice
                <NativeSelect
                  value={settings.playback.voice}
                  disabled={saving}
                  onChange={(e) => void save({ tts_voice: e.target.value }, "Voice saved.")}
                >
                  <option value="">Browser default</option>
                  {settings.playback.voice && !voices.includes(settings.playback.voice) && (
                    <option value={settings.playback.voice}>{settings.playback.voice} (not available here)</option>
                  )}
                  {voices.map((v) => (
                    <option key={v} value={v}>
                      {v}
                    </option>
                  ))}
                </NativeSelect>
              </label>
            )}
            <label>
              Speed
              <NativeSelect
                value={String(settings.playback.rate)}
                disabled={saving}
                onChange={(e) => void save({ tts_rate: Number(e.target.value) }, "Reading speed saved.")}
              >
                {[0.8, 0.9, 1, 1.1, 1.2].map((r) => (
                  <option key={r} value={String(r)}>
                    {r === 1 ? "Normal" : `${r}x`}
                  </option>
                ))}
              </NativeSelect>
            </label>
            {speech.supported ? (
              <div className="row">
                <Button
                  type="button"
                  onClick={() =>
                    speech.speak("This is how questions will sound.", {
                      voice: settings.playback.voice || undefined,
                      rate: settings.playback.rate,
                      audioUrl:
                        settings.playback.engine === "local"
                          ? `/api/v1/voice/sample?voice=${encodeURIComponent(settings.playback.natural_voice)}`
                          : undefined,
                    })
                  }
                >
                  Play a sample
                </Button>
              </div>
            ) : (
              <p className="muted">This browser cannot read text aloud.</p>
            )}
          </div>

          <h2>Recordings</h2>
          <p className="muted">
            Recordings are kept on this computer until you delete them, unless you set a limit here. Transcripts,
            measurements and feedback are kept either way.
          </p>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void save(
                retention.trim() === ""
                  ? { keep_audio_forever: true }
                  : { audio_retention_days: Number(retention) },
                retention.trim() === ""
                  ? "Recordings are kept until you delete them."
                  : `Recordings older than ${retention} day(s) are deleted, starting now.`,
              );
            }}
          >
            <label>
              Delete recordings after this many days (leave empty to keep them)
              <Input
                type="number"
                min={1}
                max={3650}
                step={1}
                value={retention}
                onChange={(e) => setRetention(e.target.value)}
              />
            </label>
            <div>
              <Button type="submit" disabled={saving}>
                Save recording setting
              </Button>
            </div>
          </form>

          <UsageSection />
          <BackupSection />
          <CleanupSection />

          <h2>Delete practice data</h2>
          <p className="muted">
            Single sessions can be exported or deleted from History. This removes every session, recording,
            transcript and report, every interview plan with its pasted job description, your profile, facts and
            stories, every source in the knowledge base, and your goals and daily plans. Settings, the usage log, the activity log
            and your backups stay.
          </p>
          <ConfirmButton
            label="Delete all practice data"
            question="Delete every practice session with its recordings, transcripts, measurements and feedback, every interview plan, your profile, facts and stories, your knowledge base sources, and your goals and daily plans? This cannot be undone."
            confirmLabel="Delete everything permanently"
            phrase="DELETE ALL"
            onConfirm={purge}
          />

          <ActivitySection />

          <h2>Agent smoke test</h2>
          <p className="muted">
            Sends one tiny structured request through the locked-down agent gateway.
            {settings.gateway_mode === "mock" ? " In mock mode it returns a labeled fixture." : ""}
          </p>
          <Button type="button" onClick={() => void runSmoke()} disabled={smokeBusy}>
            {smokeBusy ? "Running…" : "Run smoke test"}
          </Button>
          {smoke && (
            <p aria-live="polite">
              Result: {smoke.outcome}
              {smoke.is_fixture ? " (fixture)" : ""}
              {smoke.tool_attempts.length > 0 ? ` · blocked tool attempts: ${smoke.tool_attempts.join(", ")}` : ""}
            </p>
          )}
        </>
      )}
    </section>
  );
}
