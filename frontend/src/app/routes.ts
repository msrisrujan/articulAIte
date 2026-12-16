// Navigation from spec section 3. `milestone` says when each surface is built.
export interface NavItem {
  path: string;
  label: string;
  milestone: string;
  summary: string;
}

export const NAV: NavItem[] = [
  { path: "/", label: "Today", milestone: "2b", summary: "Daily plan with reasons, sessions to resume, weakest topics and goals." },
  { path: "/practice/new", label: "Practice", milestone: "1a", summary: "Set up a session: mode, topic, difficulty, feedback timing." },
  { path: "/trainer", label: "Articulation trainer", milestone: "4", summary: "One prompt, several rounds, one thing to change each time." },
  { path: "/history", label: "History", milestone: "1b", summary: "Search, compare, export and delete past sessions." },
  { path: "/interviews", label: "Interview lab", milestone: "2a", summary: "Paste a job description, get an interview plan with coverage." },
  { path: "/technical", label: "Technical lab", milestone: "2a", summary: "Technical questions by topic: deep dives, teach-backs, system design." },
  { path: "/leadership", label: "Executive gym", milestone: "2a", summary: "Leadership, briefing and behavioral questions by topic." },
  { path: "/presentations", label: "Presentation studio", milestone: "2a", summary: "Rehearse your own presentation against its purpose, audience and time." },
  { path: "/topics", label: "Your topics", milestone: "5", summary: "Add your own topics and questions to practise." },
  { path: "/knowledge", label: "Knowledge base", milestone: "2b", summary: "Import, review, approve and search your own sources." },
  { path: "/progress", label: "Progress", milestone: "2b", summary: "Trends over comparable answers, criteria, recurring gaps, topics and the baseline." },
  { path: "/profile", label: "Profile and stories", milestone: "2a", summary: "Your profile, confirmed facts and story bank." },
  { path: "/rubrics", label: "Rubric studio", milestone: "3", summary: "Inspect, clone, edit and publish rubric versions." },
  { path: "/settings", label: "Settings", milestone: "0", summary: "Health, speech, playback, usage caps, recordings, deletion." },
];
