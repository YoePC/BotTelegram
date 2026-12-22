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


http.route({
  path: "/bot/admin/matches/create",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const adminId = Number(body.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const id = await ctx.runMutation(internal.matches.create, {
        title: String(body.title ?? ""), game: String(body.game ?? ""),
        scheduled_at: String(body.scheduled_at ?? ""), admin_id: adminId,
        competition_id: body.competition_id === undefined || body.competition_id === null
          ? undefined : Number(body.competition_id),
      });
      if (typeof id === "string") return json({ error: id }, 409);
      return json({ match_id: id }, 201);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/matches/list",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const params = new URL(request.url).searchParams;
      const rows = await ctx.runQuery(internal.matches.list, {
        limit: params.has("limit") ? Number(params.get("limit")) : undefined,
        include_all: params.get("include_all") === "true",
      });
      return json(rows);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/competitions/matches",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const competitionId = Number(new URL(request.url).searchParams.get("competition_id"));
      return json(await ctx.runQuery(internal.matches.listByCompetition, {
        competition_id: competitionId,
      }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/matches/get-for-betting",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const matchId = Number(new URL(request.url).searchParams.get("match_id"));
      const row = await ctx.runQuery(internal.matches.getForBetting, { match_id: matchId });
      return row ? json(row) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/matches/start",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const adminId = Number(body.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const result = await ctx.runMutation(internal.matches.setLive, {
        match_id: Number(body.match_id), admin_id: adminId,
      });
      return result.status === "ok" ? json(result) : json(result, result.status === "not_found" ? 404 : 409);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/matches/result",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const adminId = Number(body.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const result = await ctx.runMutation(internal.matches.publishResult, {
        match_id: Number(body.match_id), winner: String(body.winner ?? ""),
        details: String(body.details ?? ""), admin_id: adminId,
      });
      return result === "ok" ? json({ status: result })
        : json({ error: result }, result === "not_found" ? 404 : 409);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/matches/streams/add",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const adminId = Number(body.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const added = await ctx.runMutation(internal.matches.addStream, {
        match_id: Number(body.match_id), platform: String(body.platform ?? ""),
        url: String(body.url ?? ""), admin_id: adminId,
      });
      return added ? json({ added: true }, 201) : json({ error: "match_not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/matches/streams",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const limit = new URL(request.url).searchParams.get("limit");
      return json(await ctx.runQuery(internal.matches.listStreams, {
        limit: limit === null ? undefined : Number(limit),
      }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});


http.route({
  path: "/bot/wallet/get",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const telegramId = Number(new URL(request.url).searchParams.get("telegram_id"));
      const wallet = await ctx.runQuery(internal.bets.getWallet, { telegram_id: telegramId });
      return wallet ? json(wallet) : json({ error: "wallet_not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/bets/place",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      const result = await ctx.runMutation(internal.bets.placeBet, {
        match_id: Number(body.match_id), user_id: Number(body.user_id),
        side: String(body.side ?? ""), amount: Number(body.amount),
      });
      return json(result, result.status === "waiting" ? 201 : 200);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/bets/raise",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      return json(await ctx.runMutation(internal.bets.raiseBet, {
        bet_id: Number(body.bet_id), user_id: Number(body.user_id),
        new_amount: Number(body.new_amount),
      }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/bets/open",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const matchId = Number(new URL(request.url).searchParams.get("match_id"));
      return json(await ctx.runQuery(internal.bets.listOpenBets, { match_id: matchId }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/bets/accept",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      return json(await ctx.runMutation(internal.bets.acceptBet, {
        bet_id: Number(body.bet_id), user_id: Number(body.user_id),
      }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/bets/market",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const matchId = Number(new URL(request.url).searchParams.get("match_id"));
      return json(await ctx.runQuery(internal.bets.getMarket, { match_id: matchId }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/bets/user",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const params = new URL(request.url).searchParams;
      return json(await ctx.runQuery(internal.bets.listUserBets, {
        user_id: Number(params.get("user_id")),
        limit: params.has("limit") ? Number(params.get("limit")) : undefined,
      }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/bets/commissions",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const adminId = Number(new URL(request.url).searchParams.get("admin_id"));
    if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
    try {
      return json(await ctx.runQuery(internal.bets.getCommissions, {}));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});


http.route({
  path: "/bot/wallet/recharge",
  method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request);
      return json(await ctx.runMutation(internal.bets.claimRecharge, {
        telegram_id: Number(body.telegram_id),
      }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

export default http;
