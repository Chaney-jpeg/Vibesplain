export function LoginForm() {
  async function submit(email: string, password: string) {
    return fetch("/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  }

  return { submit };
}
