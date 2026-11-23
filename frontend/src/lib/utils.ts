import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

/** 合并 Tailwind 语义类名，避免样式覆盖冲突 */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}
