import { useEffect, useRef } from "react";

export function ResizeHandle({ label, value, min, max, direction, onResize, className }: {
  label: string;
  value: number;
  min: number;
  max: () => number;
  direction: 1 | -1;
  onResize: (width: number) => void;
  className: string;
}) {
  const stopDragging = useRef<(() => void) | null>(null);
  useEffect(() => () => stopDragging.current?.(), []);

  const resize = (next: number) => onResize(Math.max(min, Math.min(max(), next)));

  return <div
    role="separator"
    aria-label={label}
    aria-orientation="vertical"
    aria-valuemin={min}
    aria-valuemax={Math.max(min, max())}
    aria-valuenow={value}
    tabIndex={0}
    className={`resize-handle ${className}`}
    onKeyDown={event => {
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        resize(value + (event.key === "ArrowRight" ? 16 : -16) * direction);
      } else if (event.key === "Home" || event.key === "End") {
        event.preventDefault();
        resize(event.key === "Home" ? min : max());
      }
    }}
    onPointerDown={event => {
      if (event.button !== 0) return;
      event.preventDefault();
      stopDragging.current?.();
      const startX = event.clientX;
      const startWidth = value;
      const pointerId = event.pointerId;
      const move = (next: PointerEvent) => {
        if (next.pointerId === pointerId) resize(startWidth + (next.clientX - startX) * direction);
      };
      const stop = (next: PointerEvent) => {
        if (next.pointerId !== pointerId) return;
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", stop);
        window.removeEventListener("pointercancel", stop);
        stopDragging.current = null;
      };
      stopDragging.current = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", stop);
        window.removeEventListener("pointercancel", stop);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", stop);
      window.addEventListener("pointercancel", stop);
    }}
  />;
}
