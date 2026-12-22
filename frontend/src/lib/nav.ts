/** Dashboard navigation. `permission` hides the item when the user lacks it in the current brand. */
export type NavItem = { href: string; label: string; permission?: string; superAdmin?: boolean; phase?: number };
export type NavGroup = { title: string; items: NavItem[] };

export const NAV: NavGroup[] = [
  {
    title: "Operations",
    items: [
      { href: "/overview", label: "Overview" },
      { href: "/orders", label: "Orders", permission: "orders:view" },
      { href: "/ndr-queue", label: "NDR Queue", permission: "orders:view" },
      { href: "/campaigns", label: "Call Campaigns", permission: "calls:view" },
      { href: "/calls", label: "Call History", permission: "calls:view" },
      { href: "/responses", label: "Customer Responses", permission: "calls:view" },
    ],
  },
  {
    title: "AI Training Lab",
    items: [
      { href: "/ai-lab", label: "Training Lab", permission: "ai_lab:manage" },
      { href: "/datasets", label: "Dataset Manager", permission: "ai_lab:manage" },
      { href: "/asr-models", label: "ASR Models", permission: "ai_lab:manage" },
      { href: "/tts-models", label: "TTS Models", permission: "ai_lab:manage" },
      { href: "/conversation-models", label: "Conversation Models", permission: "ai_lab:manage" },
      { href: "/model-registry", label: "Model Registry", permission: "ai_lab:manage" },
    ],
  },
  {
    title: "Configuration",
    items: [
      { href: "/brands", label: "Brand Management", permission: "brand:view" },
      { href: "/script", label: "Call Script", permission: "brand:view" },
      { href: "/voice", label: "Voice Configuration", permission: "brand:view" },
      { href: "/languages", label: "Languages", permission: "brand:view" },
      { href: "/telephony", label: "Telephony Settings", permission: "settings:manage", phase: 10 },
      { href: "/webhooks", label: "Webhook Settings", permission: "orders:view" },
      { href: "/team", label: "Team Management", permission: "team:view" },
    ],
  },
  {
    title: "Insights & Admin",
    items: [
      { href: "/usage", label: "Usage Analytics", permission: "reports:view" },
      { href: "/costs", label: "Cost Analytics", permission: "reports:view" },
      { href: "/audit-logs", label: "Audit Logs", permission: "audit:view" },
      { href: "/system-health", label: "System Health", superAdmin: true },
      { href: "/settings", label: "Settings" },
    ],
  },
];

export const ALL_ITEMS = NAV.flatMap((g) => g.items);
