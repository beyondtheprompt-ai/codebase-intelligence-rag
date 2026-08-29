import type { Session } from "./session";

/** Renders a short session badge. */
export function Badge({ session }: { session: Session }) {
  return <span className="badge">{session.token}</span>;
}
