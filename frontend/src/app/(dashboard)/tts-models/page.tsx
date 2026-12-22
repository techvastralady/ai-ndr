"use client";

import { TaskModelsPage } from "@/components/lab/Catalog";

export default function Page() {
  return <TaskModelsPage task="tts" title="TTS Models" phase={5} intro="Text-to-speech voices. Only licensed voices, or voices recorded with explicit voice-cloning consent." />;
}
