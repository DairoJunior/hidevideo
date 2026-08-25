import type { ReactNode } from "react";
import styles from "./ui.module.css";
export function Disclosure({ title, children, open = false }: { title: string; children: ReactNode; open?: boolean }) { return <details className={styles.disclosure} open={open}><summary>{title}</summary>{children}</details>; }
