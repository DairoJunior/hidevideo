"use client";
import { MediaWorkflow } from "@/features/media-workflow/MediaWorkflow";
import { useSession } from "./useSession";
export function SessionAwareWorkflow() { const session = useSession(); return <MediaWorkflow role={session.user?.role === "admin" ? "admin" : "user"} />; }
