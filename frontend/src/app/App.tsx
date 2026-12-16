import { useEffect, useRef } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import {
  AudioLines,
  BriefcaseBusiness,
  ClipboardCheck,
  Cpu,
  History,
  Library,
  ListPlus,
  Mic,
  Moon,
  Presentation,
  Repeat2,
  Settings,
  Sun,
  SunMedium,
  TrendingUp,
  UserRound,
  Users,
  type LucideIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";
import { NAV } from "./routes";
import { useTheme } from "./theme";
import { TodayPage } from "../features/today/TodayPage";
import { SettingsPage } from "../features/settings/SettingsPage";
import { NewPracticePage } from "../features/practice/NewPracticePage";
import { SessionPage } from "../features/practice/SessionPage";
import { TrainerPage } from "../features/trainer/TrainerPage";
import { DrillPage } from "../features/trainer/DrillPage";
import { HistoryPage } from "../features/history/HistoryPage";
import { SessionReportPage } from "../features/reports/SessionReportPage";
import { PlaceholderPage } from "../features/placeholder/PlaceholderPage";
import { InterviewLabPage } from "../features/interviews/InterviewLabPage";
import { InterviewPlanPage } from "../features/interviews/InterviewPlanPage";
import { ExecutiveGymPage, TechnicalLabPage } from "../features/catalog/CatalogPage";
import { PresentationStudioPage } from "../features/presentations/PresentationStudioPage";
import { ProfilePage } from "../features/profile/ProfilePage";
import { KnowledgePage } from "../features/knowledge/KnowledgePage";
import { SourcePage } from "../features/knowledge/SourcePage";
import { ProgressPage } from "../features/progress/ProgressPage";
import { RubricStudioPage } from "../features/rubrics/RubricStudioPage";
import { TopicsPage } from "../features/topics/TopicsPage";
import { RubricVersionPage } from "../features/rubrics/RubricVersionPage";
import { CalibrationPage, CalibrationRunPage } from "../features/rubrics/CalibrationPage";

const BUILT = new Set([
  "/",
  "/settings",
  "/practice/new",
  "/trainer",
  "/history",
  "/interviews",
  "/technical",
  "/leadership",
  "/presentations",
  "/profile",
  "/knowledge",
  "/topics",
  "/progress",
  "/rubrics",
]);

const APP_NAME = "ArticulAIte";

/** After a screen change, name the tab after the screen's heading and move focus to the
 * content so a screen reader announces the new screen (not on the first load). */
function usePageAnnouncements() {
  const location = useLocation();
  const previous = useRef(location.pathname); // the first screen keeps the browser's own focus
  useEffect(() => {
    const name = () => {
      const heading = document.querySelector("main h1")?.textContent?.trim();
      document.title = heading && heading !== APP_NAME ? `${heading} · ${APP_NAME}` : APP_NAME;
    };
    name();
    // Pages that load their data rename the tab once their heading arrives.
    const main = document.getElementById("main");
    const watcher = new MutationObserver(name);
    if (main) watcher.observe(main, { childList: true, subtree: true, characterData: true });
    if (previous.current !== location.pathname) main?.focus({ preventScroll: false });
    previous.current = location.pathname;
    return () => watcher.disconnect();
  }, [location.pathname]);
}

const GROUPS: { label: string; paths: string[] }[] = [
  { label: "Practice", paths: ["/", "/practice/new", "/trainer", "/history"] },
  { label: "Labs", paths: ["/interviews", "/technical", "/leadership", "/presentations"] },
  { label: "Library", paths: ["/topics", "/knowledge", "/progress", "/profile"] },
  { label: "Studio", paths: ["/rubrics", "/settings"] },
];

const ICONS: Record<string, LucideIcon> = {
  "/": Sun,
  "/practice/new": Mic,
  "/trainer": Repeat2,
  "/history": History,
  "/interviews": BriefcaseBusiness,
  "/technical": Cpu,
  "/leadership": Users,
  "/presentations": Presentation,
  "/topics": ListPlus,
  "/knowledge": Library,
  "/progress": TrendingUp,
  "/profile": UserRound,
  "/rubrics": ClipboardCheck,
  "/settings": Settings,
};

function navClass({ isActive }: { isActive: boolean }) {
  return cn(
    "group flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm font-medium whitespace-nowrap text-muted-foreground transition-colors",
    "hover:bg-sidebar-accent hover:text-foreground",
    isActive && "active bg-background text-foreground shadow-xs ring-1 ring-border",
  );
}

export function App() {
  const [theme, toggleTheme] = useTheme();
  usePageAnnouncements();
  const byPath = new Map(NAV.map((n) => [n.path, n]));
  const grouped = new Set(GROUPS.flatMap((g) => g.paths));
  const groups = [...GROUPS, { label: "More", paths: NAV.filter((n) => !grouped.has(n.path)).map((n) => n.path) }];
  return (
    <div className="flex min-h-svh flex-col md:flex-row">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <nav
        className="sidebar flex shrink-0 flex-col gap-4 border-b bg-sidebar px-3 pt-4 pb-3 md:border-b-0 text-sidebar-foreground md:sticky md:top-0 md:h-svh md:w-64 md:gap-6 md:overflow-y-auto md:py-5"
        aria-label="Main"
      >
        <div className="brand flex items-center gap-2.5 px-2">
          <span
            aria-hidden="true"
            className="grid size-8 place-items-center rounded-lg bg-primary text-primary-foreground shadow-sm"
          >
            <AudioLines className="size-4" />
          </span>
          <span className="grid leading-tight">
            <span className="text-sm font-semibold tracking-tight">ArticulAIte</span>
            <span className="text-xs text-muted-foreground">Practice out loud</span>
          </span>
        </div>
        <div className="-mx-3 flex gap-1 overflow-x-auto px-3 pb-1 md:mx-0 md:block md:space-y-5 md:overflow-visible md:px-0 md:pb-0">
          {groups
            .filter((g) => g.paths.length > 0)
            .map((g) => (
              <div key={g.label} className="flex shrink-0 md:block">
                <p className="hidden px-2.5 pb-1.5 text-[0.7rem] font-medium tracking-wider text-muted-foreground uppercase md:block">
                  {g.label}
                </p>
                <ul className="flex gap-1 md:grid md:gap-0.5">
                  {g.paths.map((path) => {
                    const item = byPath.get(path);
                    if (!item) return null;
                    const Icon = ICONS[path] ?? Sun;
                    return (
                      <li key={path} className="list-none">
                        <NavLink to={path} end={path === "/"} className={navClass}>
                          <Icon aria-hidden="true" className="size-4 shrink-0 opacity-70 group-[.active]:text-brand group-[.active]:opacity-100" />
                          {item.label}
                        </NavLink>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
        </div>
        <div className="mt-auto hidden md:block">
          <Separator className="mb-3" />
        </div>
        <Button type="button" variant="ghost" size="sm" className="theme-toggle justify-start self-start text-muted-foreground md:w-full" onClick={toggleTheme}>
          {theme === "dark" ? <SunMedium aria-hidden="true" /> : <Moon aria-hidden="true" />}
          {theme === "dark" ? "Light theme" : "Dark theme"}
        </Button>
      </nav>
      <div className="min-w-0 flex-1 md:py-2 md:pr-2">
        <main
          id="main"
          className="content min-h-full bg-background px-4 py-6 outline-none sm:px-8 md:rounded-xl md:border md:px-10 md:py-10 md:shadow-xs"
          tabIndex={-1}
        >
          <div className="mx-auto w-full max-w-4xl">
        <Routes>
          <Route path="/" element={<TodayPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/practice/new" element={<NewPracticePage />} />
          <Route path="/practice/:sessionId" element={<SessionPage />} />
          <Route path="/trainer" element={<TrainerPage />} />
          <Route path="/trainer/:sessionId" element={<DrillPage />} />
          <Route path="/reports/:sessionId" element={<SessionReportPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/interviews" element={<InterviewLabPage />} />
          <Route path="/interviews/:planId" element={<InterviewPlanPage />} />
          <Route path="/technical" element={<TechnicalLabPage />} />
          <Route path="/leadership" element={<ExecutiveGymPage />} />
          <Route path="/presentations" element={<PresentationStudioPage />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/topics" element={<TopicsPage />} />
          <Route path="/knowledge" element={<KnowledgePage />} />
          <Route path="/knowledge/:sourceId" element={<SourcePage />} />
          <Route path="/progress" element={<ProgressPage />} />
          <Route path="/rubrics" element={<RubricStudioPage />} />
          <Route path="/rubrics/calibration" element={<CalibrationPage />} />
          <Route path="/rubrics/calibration/:runId" element={<CalibrationRunPage />} />
          <Route path="/rubrics/:rubricId/:version" element={<RubricVersionPage />} />
          {NAV.filter((n) => !BUILT.has(n.path)).map((n) => (
            <Route key={n.path} path={n.path} element={<PlaceholderPage item={n} />} />
          ))}
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
          </div>
        </main>
      </div>
    </div>
  );
}
