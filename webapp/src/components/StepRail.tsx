"use client";

/**
 * The five steps, drawn across the top of the flow.
 *
 * The flow spans three routes — /upload, /process, /job — so the rail lives
 * here rather than in any one of them, and takes the current step as a number.
 * A step past the furthest one reached is disabled: it is not that the screen
 * would break, it is that step three has nothing to configure until a file has
 * been chosen in step one.
 */

export const STEP_LABELS = ["Mídia", "Modo", "Configuração", "Processamento", "Resultado"] as const;

export interface StepRailProps {
  /** 1-5. Which step the person is looking at. */
  current: number;
  /** 1-5. The furthest step reached; anything beyond it is not selectable. */
  reached?: number;
  /** Given a step number, go there. Omit to render the rail inert. */
  onNavigate?: (step: number) => void;
}

export function StepRail({ current, reached = current, onNavigate }: StepRailProps) {
  return (
    <nav aria-label="Etapas do processamento">
      <ol className="steps">
        {STEP_LABELS.map((label, index) => {
          const step = index + 1;
          const locked = step > reached || onNavigate === undefined;
          return (
            <li key={label}>
              <button
                type="button"
                className="hv-step"
                data-on={step <= current}
                disabled={locked}
                aria-current={step === current ? "step" : undefined}
                onClick={() => onNavigate?.(step)}
              >
                <span className="n">{String(step).padStart(2, "0")}</span>
                <span className="label">{label}</span>
              </button>
              {step < STEP_LABELS.length ? <span className="step-line" aria-hidden="true" /> : null}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
