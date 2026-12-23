// Mirrors password_problem() in tns/components/webserver/auth.py.
export const MIN_PASSWORD_LENGTH = 8;

export function passwordProblem(password: string): string | null {
  if (password.length < MIN_PASSWORD_LENGTH) {
    return `Password must be at least ${MIN_PASSWORD_LENGTH} characters.`;
  }
  if (!/\p{L}/u.test(password) || !/\d/.test(password)) {
    return "Password must contain both letters and numbers.";
  }
  return null;
}
