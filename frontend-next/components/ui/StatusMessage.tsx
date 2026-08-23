import type { ReactNode } from "react";
import styles from "./ui.module.css";
export function StatusMessage({ children }: { children: ReactNode }) { return <div className={styles.status} role="status">{children}</div>; }
