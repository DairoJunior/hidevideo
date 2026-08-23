"use client";
import { useEffect, useRef, useState } from "react";
import type { UserRole } from "@/lib/api/contracts";
import { readJob } from "./jobClient";
import { isTerminal, mergeJobUpdate, type TrackedJob } from "./jobTracker";
export type { TrackedJob } from "./jobTracker";

const delays = [2000, 3000, 5000, 8000, 13000];

export function useJobTracker(seed: TrackedJob[], role: UserRole = "user") {
  const [jobs, setJobs] = useState(seed);
  const attempts = useRef<Record<string, number>>({});
  useEffect(() => {
    const active = jobs.filter((job) => !isTerminal(job.status));
    if (!active.length) return;
    const delay = Math.min(...active.map((job) => delays[Math.min(attempts.current[job.jobId] ?? 0, delays.length - 1)]));
    const timer = window.setTimeout(async () => {
      const updated = await Promise.all(jobs.map(async (job) => {
        if (isTerminal(job.status)) return job;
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
  }, [jobs, role]);
  return { jobs, setJobs };
}
