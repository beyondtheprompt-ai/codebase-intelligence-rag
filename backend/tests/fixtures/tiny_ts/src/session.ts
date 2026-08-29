/** Session handling for the fixture app. */
import { formatUser } from "./format";

export interface Session {
  token: string;
  userId: number;
}

export enum Role {
  Admin,
  Guest,
}

export class SessionStore {
  private sessions: Session[] = [];

  add(session: Session): void {
    this.sessions.push(session);
  }

  find(token: string): Session | undefined {
    return this.sessions.find((s) => s.token === token);
  }
}

export function createSession(userId: number): Session {
  return { token: String(userId), userId };
}

export const describeSession = (session: Session): string =>
  formatUser(session.userId);
