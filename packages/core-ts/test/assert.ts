export function equal<T>(actual: T, expected: T, message?: string): void {
  if (actual !== expected) {
    throw new Error(`${message ?? "assertion failed"}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

export function ok(condition: unknown, message?: string): void {
  if (!condition) {
    throw new Error(message ?? "expected a truthy value");
  }
}

export function notEqual<T>(actual: T, expected: T, message?: string): void {
  if (actual === expected) {
    throw new Error(`${message ?? "assertion failed"}: expected ${String(actual)} not to equal ${String(expected)}`);
  }
}

export function deepEqual<T>(actual: T, expected: T, message?: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${message ?? "assertion failed"}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

export function throws(fn: () => void, message?: string): void {
  try {
    fn();
  } catch {
    return;
  }
  throw new Error(message ?? "expected function to throw");
}
