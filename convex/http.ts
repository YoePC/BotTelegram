import { httpRouter } from "convex/server";
import { httpAction } from "./_generated/server";
import { internal } from "./_generated/api";

const http = httpRouter();

function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

function authorized(request: Request): boolean {
  const expected = process.env.BOT_API_SECRET;
  const supplied = request.headers.get("authorization") ?? "";
  return Boolean(expected && supplied === `Bearer ${expected}`);
}

function configuredAdmin(adminId: number): boolean {
  if (!Number.isSafeInteger(adminId) || adminId <= 0) return false;
  const ids = (process.env.BOT_ADMIN_IDS ?? "")
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
  return ids.includes(String(adminId));
}

async function readJson(request: Request): Promise<Record<string, unknown>> {
  const value: unknown = await request.json();
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("El cuerpo debe ser un objeto JSON.");
  }
  return value as Record<string, unknown>;
}

http.route({
  path: "/bot/users/register",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const result = await ctx.runMutation(internal.users.register, {
        telegram_id: Number(body.telegram_id),
        username: typeof body.username === "string" ? body.username : undefined,
        first_name: String(body.first_name ?? ""),
      });
      return json(result);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/users/get",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const telegramId = Number(new URL(request.url).searchParams.get("telegram_id"));
    try {
      const user = await ctx.runQuery(internal.users.get, { telegram_id: telegramId });
      return user ? json(user) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/users/display-name",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const updated = await ctx.runMutation(internal.users.setDisplayName, {
        telegram_id: Number(body.telegram_id),
        display_name: String(body.display_name ?? ""),
      });
      return updated ? json({ updated: true }) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/users/ban",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const adminId = Number(body.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      if (typeof body.banned !== "boolean") {
        return json({ error: "banned_must_be_boolean" }, 400);
      }
      const updated = await ctx.runMutation(internal.users.setBanned, {
        telegram_id: Number(body.telegram_id),
        banned: body.banned,
        admin_id: adminId,
      });
      return updated ? json({ updated: true }) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/robots/create",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const result = await ctx.runMutation(internal.robots.create, {
        name: String(body.name ?? ""),
        description: String(body.description ?? ""),
        owner_telegram_id: Number(body.owner_telegram_id),
      });
      return json({ robot_id: result });
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/robots/list",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const ownerId = Number(new URL(request.url).searchParams.get("owner_telegram_id"));
    try {
      const robots = await ctx.runQuery(internal.robots.listByOwner, {
        owner_telegram_id: ownerId,
      });
      return json(robots);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/robots/get",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const robotId = Number(new URL(request.url).searchParams.get("robot_id"));
    try {
      const robot = await ctx.runQuery(internal.robots.get, { robot_id: robotId });
      return robot ? json(robot) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});


http.route({
  path: "/bot/competitions/list",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const includeFinished = new URL(request.url).searchParams.get("include_finished") === "true";
      const rows = await ctx.runQuery(internal.competitions.list, {
        include_finished: includeFinished,
      });
      return json(rows);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/competitions/get",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const competitionId = Number(new URL(request.url).searchParams.get("competition_id"));
      const row = await ctx.runQuery(internal.competitions.get, { competition_id: competitionId });
      return row ? json(row) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/competitions/create",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const adminId = Number(body.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const id = await ctx.runMutation(internal.competitions.create, {
        name: String(body.name ?? ""),
        description: String(body.description ?? ""),
        starts_at: String(body.starts_at ?? ""),
        ends_at: String(body.ends_at ?? ""),
        created_by: adminId,
      });
      return json({ competition_id: id }, 201);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/competitions/status",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const adminId = Number(body.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const updated = await ctx.runMutation(internal.competitions.setStatus, {
        competition_id: Number(body.competition_id),
        status: String(body.status ?? ""),
        admin_id: adminId,
      });
      return updated ? json({ updated: true }) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/competitions/register-robot",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const result = await ctx.runMutation(internal.competitions.registerRobot, {
        competition_id: Number(body.competition_id),
        robot_id: Number(body.robot_id),
        telegram_id: Number(body.telegram_id),
      });
      return json(result);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/competitions/robots",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const competitionId = Number(new URL(request.url).searchParams.get("competition_id"));
      const rows = await ctx.runQuery(internal.competitions.listRobots, {
        competition_id: competitionId,
      });
      return json(rows);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

export default http;
