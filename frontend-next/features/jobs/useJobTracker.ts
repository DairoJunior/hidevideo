"use client";
import { useEffect, useRef, useState } from "react";
import type { UserRole } from "@/lib/api/contracts";
import { readJob } from "./jobClient";
import { isTerminal, mergeJobUpdate, socketJobUpdate, socketUrl, type TrackedJob } from "./jobTracker";
export type { TrackedJob } from "./jobTracker";

const delays = [2000, 3000, 5000, 8000, 13000];

export function useJobTracker(seed: TrackedJob[], role: UserRole = "user") {
  const [jobs, setJobs] = useState(seed);
  const [liveJobIds, setLiveJobIds] = useState<Set<string>>(() => new Set());
  const attempts = useRef<Record<string, number>>({});
  const activeKey = jobs.filter((job) => !isTerminal(job.status)).map((job) => job.jobId).sort().join(",");

  useEffect(() => {
    if (!activeKey || typeof WebSocket === "undefined") return;
    const sockets = activeKey.split(",").map((jobId) => {
      const socket = new WebSocket(socketUrl(jobId, window.location));
      socket.onopen = () => setLiveJobIds((current) => new Set(current).add(jobId));
      socket.onmessage = (event) => {
        try {
          const update = socketJobUpdate(JSON.parse(event.data));
          setJobs((current) => current.map((job) => job.jobId === jobId ? mergeJobUpdate(job, update, role) : job));
          if (isTerminal(update.status)) socket.close();
        } catch {
          // A malformed message is ignored; bounded polling remains available.
        }
      };
      const leaveLiveMode = () => setLiveJobIds((current) => {
        if (!current.has(jobId)) return current;
        const next = new Set(current); next.delete(jobId); return next;
      });
      socket.onerror = leaveLiveMode;
      socket.onclose = leaveLiveMode;
      return socket;
    });
    return () => sockets.forEach((socket) => socket.close());
  }, [activeKey, role]);

  useEffect(() => {
    const active = jobs.filter((job) => !isTerminal(job.status) && !liveJobIds.has(job.jobId));
    if (!active.length) return;
    const delay = Math.min(...active.map((job) => delays[Math.min(attempts.current[job.jobId] ?? 0, delays.length - 1)]));
    const timer = window.setTimeout(async () => {
      const updated = await Promise.all(jobs.map(async (job) => {
        if (isTerminal(job.status) || liveJobIds.has(job.jobId)) return job;
        try {
          const data = await readJob(job.jobId);
          attempts.current[job.jobId] = 0;
          return mergeJobUpdate(job, data, role);
        } catch {
          attempts.current[job.jobId] = (attempts.current[job.jobId] ?? 0) + 1;
          return job;
        }
      }));
      setJobs(updated);
    }, delay);
    return () => window.clearTimeout(timer);
  }, [jobs, liveJobIds, role]);
  return { jobs, setJobs };
}
