import type { TrackedJob } from "./useJobTracker";
import styles from "./results.module.css";
export function ResultsList({ jobs }: { jobs: TrackedJob[] }) { return <ul className={styles.list}>{jobs.map((job) => <li className={styles.row} key={job.jobId}><div><strong>{job.name}</strong><span>{job.error ?? job.stage}</span></div>{job.status === "completed" ? <a className={styles.download} href={`/api/export/${encodeURIComponent(job.jobId)}`}>Baixar {job.name}</a> : <progress aria-label={`Progresso de ${job.name}`} max="100" value={job.progress}>{job.progress}%</progress>}</li>)}</ul>; }
