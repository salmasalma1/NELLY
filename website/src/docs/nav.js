import { Introduction, QuickStart } from "./GettingStarted";
import { TheLoop, Perception, Worker, Safety } from "./HowItWorks";
import { Architecture, Configuration, ToolsAndTests } from "./Reference";
import { Results, Roadmap } from "./Results";

/* The docs sidebar, in reading order. The slug is the URL: #/docs/<slug>. */
export const DOC_GROUPS = [
  {
    title: "Get started",
    pages: [
      { slug: "introduction", title: "Introduction", Component: Introduction },
      { slug: "quick-start", title: "Quick start", Component: QuickStart },
    ],
  },
  {
    title: "How it works",
    pages: [
      { slug: "the-loop", title: "The loop", Component: TheLoop },
      { slug: "perception", title: "Reading the screen", Component: Perception },
      { slug: "worker", title: "The worker", Component: Worker },
      { slug: "safety", title: "Safety and privacy", Component: Safety },
    ],
  },
  {
    title: "Reference",
    pages: [
      { slug: "architecture", title: "Architecture", Component: Architecture },
      { slug: "configuration", title: "Configuration", Component: Configuration },
      { slug: "tools", title: "Tools and tests", Component: ToolsAndTests },
    ],
  },
  {
    title: "Project",
    pages: [
      { slug: "results", title: "Results", Component: Results },
      { slug: "roadmap", title: "Roadmap", Component: Roadmap },
    ],
  },
];

export const DOC_PAGES = DOC_GROUPS.flatMap((g) => g.pages.map((p) => ({ ...p, group: g.title })));
