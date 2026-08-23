import styles from "./ui.module.css";
import { Button } from "./Button";

type Option<T extends string> = { value: T; label: string; disabled?: boolean };
export function SegmentedChoice<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: Option<T>[]; onChange: (value: T) => void }) {
  return <fieldset className={styles.segments}><legend>{label}</legend>{options.map((option) => <Button key={option.value} type="button" aria-pressed={value === option.value} className={value === option.value ? styles.segmentActive : ""} disabled={option.disabled} onClick={() => onChange(option.value)}>{option.label}</Button>)}</fieldset>;
}
