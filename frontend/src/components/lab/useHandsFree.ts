"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Hands-free test call on this computer: the microphone stays open and a simple voice-activity detector decides when
 * the customer starts and stops talking (like the phone pipeline: ~0.15 s to start, 0.7 s of quiet to end a turn).
 * Each finished turn is handed over as an audio blob; talking while the agent speaks interrupts it (barge-in);
 * 7 s of silence after the agent has finished counts as the customer staying silent.
 * Audio never leaves this page except the turn blobs the caller uploads to our own server.
 */
export type HandsFreeStatus = "off" | "listening" | "hearing" | "waiting";

type Options = {
  onUtterance: (audio: Blob) => void;
  onSilence: () => void;
  onBargeIn: () => void;
  agentSpeaking: boolean;
  busy: boolean;
};

const START_MS = 150;
const END_SILENCE_MS = 700;
const MAX_TURN_MS = 15000;
const MIN_TURN_MS = 400;
const SILENCE_TIMEOUT_MS = 7000;
const TICK_MS = 30;

export function useHandsFree(opts: Options) {
  const [status, setStatus] = useState<HandsFreeStatus>("off");
  const [level, setLevel] = useState(-90);
  const optsRef = useRef(opts);
  useEffect(() => {
    optsRef.current = opts;
  });
  const cleanup = useRef<(() => void) | null>(null);

  const stop = useCallback(() => {
    cleanup.current?.();
    cleanup.current = null;
    setStatus("off");
  }, []);

  const start = useCallback(async () => {
    if (cleanup.current) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    const ctx = new AudioContext();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const buf = new Float32Array(analyser.fftSize);

    let floor = -60;
    let speaking = false;
    let run = 0;
    let quiet = 0;
    let turnStart = 0;
    let lastActivity = performance.now();
    let recorder: MediaRecorder | null = null;
    let chunks: Blob[] = [];

    const finishTurn = () => {
      const rec = recorder;
      const began = turnStart;
      recorder = null;
      speaking = false;
      run = 0;
      if (!rec) return;
      rec.onstop = () => {
        const tooShort =
          performance.now() - began < MIN_TURN_MS + END_SILENCE_MS;
        const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
        chunks = [];
        if (!tooShort) optsRef.current.onUtterance(blob); // a click or a cough is not a turn
      };
      rec.stop();
    };

    const timer = window.setInterval(() => {
      analyser.getFloatTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
      const db = 20 * Math.log10(Math.sqrt(sum / buf.length) + 1e-9);
      setLevel(db);
      const { agentSpeaking, busy } = optsRef.current;
      if (!speaking) floor = db < floor ? db : 0.995 * floor + 0.005 * db; // learn the room noise
      // while the agent talks, demand a louder voice so its own echo does not count as the customer
      const loud = db > Math.max(floor + (agentSpeaking ? 18 : 12), -50);
      const now = performance.now();

      if (!speaking) {
        run = loud ? run + TICK_MS : 0;
        if (run >= START_MS && !busy) {
          speaking = true;
          quiet = 0;
          turnStart = now;
          if (agentSpeaking) optsRef.current.onBargeIn();
          chunks = [];
          recorder = new MediaRecorder(stream);
          recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
          recorder.start();
          setStatus("hearing");
        }
      } else {
        quiet = loud ? 0 : quiet + TICK_MS;
        if (quiet >= END_SILENCE_MS || now - turnStart >= MAX_TURN_MS) {
          finishTurn();
          setStatus("waiting");
          lastActivity = now;
        }
      }

      if (speaking || agentSpeaking || busy) {
        lastActivity = now;
        if (!speaking)
          setStatus(busy || agentSpeaking ? "waiting" : "listening");
      } else {
        setStatus("listening");
        if (now - lastActivity >= SILENCE_TIMEOUT_MS) {
          lastActivity = now;
          optsRef.current.onSilence();
        }
      }
    }, TICK_MS);

    cleanup.current = () => {
      window.clearInterval(timer);
      if (recorder && recorder.state === "recording") {
        recorder.onstop = null;
        recorder.stop();
      }
      stream.getTracks().forEach((t) => t.stop());
      void ctx.close();
    };
    setStatus("listening");
  }, []);

  useEffect(() => () => cleanup.current?.(), []);
  return { status, level, start, stop };
}
