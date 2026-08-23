import { SessionAwareWorkflow } from "@/features/session/SessionAwareWorkflow";
import { SessionProvider } from "@/features/session/SessionProvider";

export default function Page() {
  return <SessionProvider><SessionAwareWorkflow /></SessionProvider>;
}
