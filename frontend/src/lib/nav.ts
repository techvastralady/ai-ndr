/** Dashboard navigation. `permission` hides the item when the user lacks it in the current brand. */
export type NavItem = { href: string; label: string; permission?: string; superAdmin?: boolean; phase?: number };
export type NavGroup = { title: string; items: NavItem[] };

export const NAV: NavGroup[] = [
  {
    title: "Operations",
    items: [
      { href: "/overview", label: "Overview" },
      { href: "/orders", label: "Orders", permission: "orders:view", phase: 3 },
      { href: "/ndr-queue", label: "NDR Queue", permission: "orders:view", phase: 3 },
      { href: "/campaigns", label: "Call Campaigns", permission: "campaigns:manage", phase: 3 },
      { href: "/calls", label: "Call History", permission: "calls:view", phase: 7 },
      { href: "/responses", label: "Customer Responses", permission: "calls:view", phase: 7 },
    ],
  },
  {
    title: "AI Training Lab",
    items: [
      { href: "/ai-lab", label: "Training Lab", permission: "ai_lab:manage", phase: 4 },
      { href: "/datasets", label: "Dataset Manager", permission: "ai_lab:manage", phase: 4 },
      { href: "/asr-models", label: "ASR Models", permission: "ai_lab:manage", phase: 5 },
      { href: "/tts-models", label: "TTS Models", permission: "ai_lab:manage", phase: 5 },
      { href: "/conversation-models", label: "Conversation Models", permission: "ai_lab:manage", phase: 6 },
      { href: "/model-registry", label: "Model Registry", permission: "ai_lab:manage", phase: 4 },
    ],
  },
  {
    title: "Configuration",
    items: [
      { href: "/brands", label: "Brand Management", permission: "brand:view" },
      { href: "/voice", label: "Voice Configuration", permission: "settings:manage", phase: 8 },
      { href: "/languages", label: "Languages", permission: "settings:manage", phase: 8 },
      { href: "/telephony", label: "Telephony Settings", permission: "settings:manage", phase: 7 },
      { href: "/webhooks", label: "Webhook Settings", permission: "settings:manage", phase: 3 },
      { href: "/team", label: "Team Management", permission: "team:view" },
    ],
  },
  {
    title: "Insights & Admin",
    items: [
      { href: "/usage", label: "Usage Analytics", permission: "reports:view", phase: 8 },
      { href: "/costs", label: "Cost Analytics", permission: "reports:view", phase: 8 },
      { href: "/audit-logs", label: "Audit Logs", permission: "audit:view" },
      { href: "/system-health", label: "System Health", superAdmin: true },
      { href: "/settings", label: "Settings" },
    ],
  },
];

export const ALL_ITEMS = NAV.flatMap((g) => g.items);
