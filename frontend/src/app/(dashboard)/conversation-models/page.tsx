"use client";

import { CatalogTable, BrandModels } from "@/components/lab/Catalog";
import { AgentEvaluation, CallSimulator } from "@/components/lab/Agent";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Conversation Models"
        description="The NDR conversation agent: understands what the customer meant (intent, date, address, phone) and follows the owner's call script and rules. Today it is rule-based on the owner's agent kit; open language models are listed below for later."
      />
      <AgentEvaluation />
      <CallSimulator />
      <CatalogTable task="nlu" />
      <BrandModels task="nlu" />
    </div>
  );
}
