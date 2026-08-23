import type { ButtonHTMLAttributes } from "react";
import styles from "./ui.module.css";

export function Button({ className = "", ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "default" | "primary" }) {
  const variant = props.variant;
  const rest = { ...props };
  delete rest.variant;
  return <button className={`${styles.button} ${variant === "primary" ? styles.buttonPrimary : ""} ${className}`} {...rest} />;
}
