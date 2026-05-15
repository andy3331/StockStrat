import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function confidenceTone(confidence: number) {
  if (confidence >= 80) return "text-success";
  if (confidence >= 65) return "text-accent";
  if (confidence >= 50) return "text-warning";
  return "text-danger";
}
