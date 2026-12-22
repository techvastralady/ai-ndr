"use client";

import { TaskModelsPage } from "@/components/lab/Catalog";

export default function Page() {
  return <TaskModelsPage task="nlu" title="Conversation Models" phase={6} intro="Small open models that understand what the customer meant (intent, dates, address) and return structured results." />;
}
