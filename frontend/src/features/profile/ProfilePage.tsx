import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiDelete, apiGet, apiPost, apiPut } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { DomainView, FactView, ProfileView, StoryView, StoryWrite } from "../../types/practice";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

const FACT_STATUS: Record<string, string> = {
  draft: "Draft: not confirmed",
  confirmed: "Confirmed by you",
  rejected: "Rejected: never used",
};
const EMPTY_STORY: StoryWrite = { title: "", situation: "", task: "", action: "", result: "", fact_ids: [], tags: [] };
const STAR: { key: "situation" | "task" | "action" | "result"; label: string }[] = [
  { key: "situation", label: "Situation" },
  { key: "task", label: "Task" },
  { key: "action", label: "Action: what you did" },
  { key: "result", label: "Result. Leave a gap rather than guess a figure." },
];

function lines(text: string): string[] {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
}

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.body.message : fallback;
}

/**
 * Career profile, facts and story bank (spec 1, 9). Everything is typed by the user.
 * The app never fills in a fact, a result or a figure.
 */
export function ProfilePage() {
  const [profile, setProfile] = useState<ProfileView | null>(null);
  const [facts, setFacts] = useState<FactView[]>([]);
  const [stories, setStories] = useState<StoryView[]>([]);
  const [domains, setDomains] = useState<DomainView[]>([]);
  const [name, setName] = useState("");
  const [roles, setRoles] = useState("");
  const [goals, setGoals] = useState("");
  const [newFact, setNewFact] = useState("");
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const [story, setStory] = useState<StoryWrite>(EMPTY_STORY);
  const [storyId, setStoryId] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const storyTitle = useRef<HTMLInputElement | null>(null);

  const reload = useCallback(async () => {
    const [p, f, s] = await Promise.all([
      apiGet<ProfileView>("/profile"),
      apiGet<FactView[]>("/profile/facts"),
      apiGet<StoryView[]>("/profile/stories"),
    ]);
    setProfile(p);
    setFacts(f);
    setStories(s);
    return p;
  }, []);

  useEffect(() => {
    reload()
      .then((p) => {
        setName(p.display_name);
        setRoles(p.target_roles.join("\n"));
        setGoals(p.goals.join("\n"));
      })
      .catch((e: unknown) => setError(message(e, "Could not load your profile.")));
    apiGet<DomainView[]>("/taxonomy")
      .then(setDomains)
      .catch(() => setDomains([]));
  }, [reload]);

  async function run(action: () => Promise<unknown>, done: string, fallback: string) {
    setError(null);
    setStatus(null);
    try {
      await action();
      await reload();
      setStatus(done);
    } catch (e) {
      setError(message(e, fallback));
    }
  }

  const saveProfile = () =>
    run(
      () => apiPut("/profile", { display_name: name, target_roles: lines(roles), goals: lines(goals) }),
      "Profile saved.",
      "Could not save your profile.",
    );

  const setSharing = (on: boolean) =>
    run(
      () => apiPut("/profile", { share_with_coach: on }),
      on ? "The coach may now use your confirmed facts." : "The coach no longer receives your facts.",
      "Could not change that setting.",
    );

  const addFact = () =>
    run(
      async () => {
        await apiPost("/profile/facts", { statement: newFact });
        setNewFact("");
      },
      "Fact added as a draft. Confirm it when you are sure it is accurate.",
      "Could not add the fact.",
    );

  const setFactStatus = (f: FactView, next: string) =>
    run(() => apiPut(`/profile/facts/${f.id}`, { status: next }), `Fact marked ${next}.`, "Could not update the fact.");

  const saveFactText = () =>
    run(
      async () => {
        if (editing) await apiPut(`/profile/facts/${editing.id}`, { statement: editing.text });
        setEditing(null);
      },
      "Fact changed. It is a draft again until you confirm the new wording.",
      "Could not update the fact.",
    );

  const saveStory = () =>
    run(
      async () => {
        if (storyId) await apiPut(`/profile/stories/${storyId}`, story);
        else await apiPost("/profile/stories", story);
        setStory(EMPTY_STORY);
        setStoryId(null);
      },
      "Story saved.",
      "Could not save the story.",
    );

  function editStory(s: StoryView) {
    setStoryId(s.id);
    setStory({
      title: s.title,
      situation: s.situation,
      task: s.task,
      action: s.action,
      result: s.result,
      fact_ids: s.fact_ids,
      tags: s.tags,
    });
    storyTitle.current?.focus(); // moves keyboard focus (and the view) to the form being edited
  }

  function toggle(list: string[] | undefined, id: string): string[] {
    const current = list ?? [];
    return current.includes(id) ? current.filter((x) => x !== id) : [...current, id];
  }

  const topicName = new Map(domains.flatMap((d) => d.topics.map((t) => [t.id, t.name] as const)));
  const storyTopics = domains.filter((d) => d.kind !== "technical");
  const usable = facts.filter((f) => f.status !== "rejected");

  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Profile and stories</h1>
      <p className="muted">
        Everything here is what you type. The app never fills in an employer, a result or a number for you, and a fact
        counts only after you confirm it.
      </p>
      {status && (
        <p role="status" className="notice">
          {status}
        </p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {profile === null && !error && <p>Loading…</p>}

      {profile !== null && (
        <>
          <h2>About you</h2>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void saveProfile();
            }}
          >
            <label>
              Name (optional)
              <Input type="text" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <label>
              Roles you are aiming for, one per line
              <Textarea rows={3} value={roles} onChange={(e) => setRoles(e.target.value)} />
            </label>
            <label>
              Goals, one per line
              <Textarea rows={3} value={goals} onChange={(e) => setGoals(e.target.value)} />
            </label>
            <div>
              <Button type="submit">Save profile</Button>
            </div>
          </form>

          <h2>Career facts</h2>
          <p className="muted">
            {profile.facts_confirmed} confirmed, {profile.facts_draft} draft, {profile.facts_rejected} rejected.
          </p>
          <label className="check">
            <Input
              type="checkbox"
              checked={profile.share_with_coach}
              onChange={(e) => void setSharing(e.target.checked)}
            />
            Let the coach use my confirmed facts
          </label>
          <p className="muted">
            When this is on, your confirmed facts are sent to the model with behavioral, leadership, briefing and
            presentation answers so coaching can refer to them. Drafts and rejected facts are never sent. Any figure
            in coaching that is not in your answer or your confirmed facts is replaced with [your figure].
          </p>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void addFact();
            }}
          >
            <label>
              New fact, in your own words
              <Textarea
                rows={2}
                maxLength={1000}
                value={newFact}
                placeholder="For example: Led a team of 12 data engineers from 2021 to 2024."
                onChange={(e) => setNewFact(e.target.value)}
              />
            </label>
            <div>
              <Button type="submit" disabled={newFact.trim().length < 3}>
                Add fact
              </Button>
            </div>
          </form>
          {facts.length > 0 && (
            <ul className="cards" aria-label="Career facts">
              {facts.map((f) => (
                <li key={f.id}>
                  {editing?.id === f.id ? (
                    <form
                      className="stack"
                      onSubmit={(e) => {
                        e.preventDefault();
                        void saveFactText();
                      }}
                    >
                      <label>
                        Fact wording
                        <Textarea
                          rows={2}
                          maxLength={1000}
                          value={editing.text}
                          onChange={(e) => setEditing({ id: f.id, text: e.target.value })}
                        />
                      </label>
                      <div className="row">
                        <Button type="submit" disabled={editing.text.trim().length < 3}>
                          Save wording
                        </Button>
                        <Button type="button" onClick={() => setEditing(null)}>
                          Cancel
                        </Button>
                      </div>
                    </form>
                  ) : (
                    <>
                      <p>{f.statement}</p>
                      <p>
                        <span className="tag">{FACT_STATUS[f.status] ?? f.status}</span>
                      </p>
                      <div className="row">
                        {f.status !== "confirmed" && (
                          <Button type="button" onClick={() => void setFactStatus(f, "confirmed")}>
                            Confirm
                          </Button>
                        )}
                        {f.status !== "rejected" && (
                          <Button type="button" onClick={() => void setFactStatus(f, "rejected")}>
                            Reject
                          </Button>
                        )}
                        <Button type="button" onClick={() => setEditing({ id: f.id, text: f.statement })}>
                          Edit
                        </Button>
                        <ConfirmButton
                          label="Delete"
                          question="Delete this fact? It is also removed from any story that links to it."
                          confirmLabel="Delete fact permanently"
                          onConfirm={() =>
                            run(
                              () => apiDelete(`/profile/facts/${f.id}?confirm=true`),
                              "Fact deleted.",
                              "Could not delete the fact.",
                            )
                          }
                        />
                      </div>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}

          <h2>Story bank</h2>
          <p className="muted">
            Stories for behavioral and leadership questions, in your words. Link the facts that back each one and tag
            the topics it fits, so interview plans can show which requirements you have a story for.
          </p>
          {stories.length > 0 && (
            <ul className="cards" aria-label="Stories">
              {stories.map((s) => (
                <li key={s.id}>
                  <h3 className="item-title">{s.title}</h3>
                  <p className="muted">
                    {s.tags.length > 0 ? s.tags.map((t) => topicName.get(t) ?? t).join(", ") : "No topics tagged"} ·{" "}
                    {s.fact_ids.length} linked fact{s.fact_ids.length === 1 ? "" : "s"}
                  </p>
                  {s.gaps.length > 0 && (
                    <>
                      <p className="label">Still open</p>
                      <ul>
                        {s.gaps.map((g) => (
                          <li key={g}>{g}</li>
                        ))}
                      </ul>
                    </>
                  )}
                  <div className="row">
                    <Button type="button" onClick={() => editStory(s)}>
                      Edit story
                    </Button>
                    <ConfirmButton
                      label="Delete"
                      question="Delete this story? Its linked facts are kept."
                      confirmLabel="Delete story permanently"
                      onConfirm={() =>
                        run(
                          () => apiDelete(`/profile/stories/${s.id}?confirm=true`),
                          "Story deleted.",
                          "Could not delete the story.",
                        )
                      }
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}

          <h3 id="story-form">{storyId ? "Edit story" : "New story"}</h3>
          <form
            className="stack wide"
            aria-labelledby="story-form"
            onSubmit={(e) => {
              e.preventDefault();
              void saveStory();
            }}
          >
            <label>
              Story title
              <Input
                type="text"
                required
                maxLength={300}
                ref={storyTitle}
                value={story.title}
                onChange={(e) => setStory({ ...story, title: e.target.value })}
              />
            </label>
            {STAR.map((part) => (
              <label key={part.key}>
                {part.label}
                <Textarea
                  rows={3}
                  maxLength={4000}
                  value={story[part.key] ?? ""}
                  onChange={(e) => setStory({ ...story, [part.key]: e.target.value })}
                />
              </label>
            ))}
            {usable.length > 0 && (
              <fieldset className="plain-fieldset">
                <legend>Facts that back this story</legend>
                {usable.map((f) => (
                  <label key={f.id} className="check">
                    <Input
                      type="checkbox"
                      checked={(story.fact_ids ?? []).includes(f.id)}
                      onChange={() => setStory({ ...story, fact_ids: toggle(story.fact_ids, f.id) })}
                    />
                    {f.statement}
                    {f.status === "draft" ? " (draft)" : ""}
                  </label>
                ))}
              </fieldset>
            )}
            {storyTopics.map((d) => (
              <fieldset key={d.id} className="plain-fieldset">
                <legend>Topics this story fits: {d.name}</legend>
                {d.topics.map((t) => (
                  <label key={t.id} className="check">
                    <Input
                      type="checkbox"
                      checked={(story.tags ?? []).includes(t.id)}
                      onChange={() => setStory({ ...story, tags: toggle(story.tags, t.id) })}
                    />
                    {t.name}
                  </label>
                ))}
              </fieldset>
            ))}
            <div className="row">
              <Button type="submit" className="primary" disabled={story.title.trim() === ""}>
                {storyId ? "Save changes" : "Add story"}
              </Button>
              {storyId && (
                <Button
                  type="button"
                  onClick={() => {
                    setStoryId(null);
                    setStory(EMPTY_STORY);
                  }}
                >
                  Cancel
                </Button>
              )}
            </div>
          </form>
        </>
      )}
    </section>
  );
}
