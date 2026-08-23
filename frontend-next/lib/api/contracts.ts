export type UserRole = "admin" | "user";
export type SessionUser = { id: string; username: string; role: UserRole; allowed_modules: string[]; active?: boolean };
export class ApiError extends Error {
  code: string; action?: string; field?: string; status: number;
  constructor(input: { code?: string; message: string; action?: string; field?: string; status: number }) { super(input.message); this.name = "ApiError"; this.code = input.code ?? "request_failed"; this.action = input.action; this.field = input.field; this.status = input.status; }
}
