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
        robot_a_id: body.robot_a_id === undefined || body.robot_a_id === null
          ? undefined : Number(body.robot_a_id),
        robot_b_id: body.robot_b_id === undefined || body.robot_b_id === null
          ? undefined : Number(body.robot_b_id),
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
      return result.status === "ok" ? json(result) : json({ error: result.status, refunded: result.refunded }, result.status === "not_found" ? 404 : 409);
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
        winner_robot_id: body.winner_robot_id === undefined || body.winner_robot_id === null
          ? undefined : Number(body.winner_robot_id),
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
  path: "/bot/bets/user/stats",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const userId = Number(new URL(request.url).searchParams.get("user_id"));
      if (!Number.isSafeInteger(userId) || userId <= 0) {
        return json({ error: "invalid_user_id" }, 400);
      }
      return json(await ctx.runQuery(internal.bets.getUserBetStats, { user_id: userId }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/leaderboards/users",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const raw = new URL(request.url).searchParams.get("limit");
      const limit = raw === null ? undefined : Number(raw);
      if (limit !== undefined && (!Number.isSafeInteger(limit) || limit < 1 || limit > 100)) {
        return json({ error: "invalid_limit" }, 400);
      }
      return json(await ctx.runQuery(internal.bets.getLeaderboard, { limit }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/leaderboards/robots",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const raw = new URL(request.url).searchParams.get("limit");
      const limit = raw === null ? undefined : Number(raw);
      if (limit !== undefined && (!Number.isSafeInteger(limit) || limit < 1 || limit > 100)) {
        return json({ error: "invalid_limit" }, 400);
      }
      return json(await ctx.runQuery(internal.robots.getLeaderboard, { limit }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/competitions/leaderboard",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const params = new URL(request.url).searchParams;
      const competitionId = Number(params.get("competition_id"));
      const rawLimit = params.get("limit");
      const limit = rawLimit === null ? undefined : Number(rawLimit);
      if (!Number.isSafeInteger(competitionId) || competitionId <= 0) {
        return json({ error: "invalid_competition_id" }, 400);
      }
      if (limit !== undefined && (!Number.isSafeInteger(limit) || limit < 1 || limit > 100)) {
        return json({ error: "invalid_limit" }, 400);
      }
      const rows = await ctx.runQuery(internal.robots.getCompetitionLeaderboard, {
        competition_id: competitionId, limit,
      });
      return rows === null ? json({ error: "not_found" }, 404) : json(rows);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/competitions/stats",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const competitionId = Number(new URL(request.url).searchParams.get("competition_id"));
      if (!Number.isSafeInteger(competitionId) || competitionId <= 0) {
        return json({ error: "invalid_competition_id" }, 400);
      }
      const stats = await ctx.runQuery(internal.competitions.getStats, { competition_id: competitionId });
      return stats ? json(stats) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/results/list",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const params = new URL(request.url).searchParams;
      const limit = params.has("limit") ? Number(params.get("limit")) : undefined;
      if (limit !== undefined && !Number.isFinite(limit)) {
        return json({ error: "invalid_limit" }, 400);
      }
      return json(await ctx.runQuery(internal.matches.listResults, { limit }));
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


http.route({
  path: "/bot/payment-methods/list", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try { return json(await ctx.runQuery(internal.finance.listPaymentMethods, {
      active_only: new URL(request.url).searchParams.get("active_only") === "true",
    })); } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/payment-methods/get", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const methodId = Number(new URL(request.url).searchParams.get("method_id"));
      if (!Number.isSafeInteger(methodId) || methodId <= 0) return json({ error: "invalid_method_id" }, 400);
      const row = await ctx.runQuery(internal.finance.getPaymentMethodForAdmin, { method_id: methodId });
      if (!row || !row.is_active) return json({ error: "not_found" }, 404);
      // El ciphertext solo viaja al servicio privado del bot; nunca se entrega al cliente Telegram.
      return json(row);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/deposits/create", method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const b = await readJson(request);
      const id = await ctx.runMutation(internal.finance.createDepositRequest, {
        user_id: Number(b.user_id), payment_method_id: Number(b.payment_method_id),
        currency: String(b.currency ?? ""), amount_minor: Number(b.amount_minor), reference: String(b.reference ?? ""),
      });
      return json({ request_id: id }, 201);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/admin/payment-methods/create", method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const b = await readJson(request), adminId = Number(b.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const id = await ctx.runMutation(internal.finance.createPaymentMethod, {
        name: String(b.name ?? ""), kind: String(b.kind ?? ""), currency: String(b.currency ?? ""),
        instructions: String(b.instructions ?? ""), recipient_label: String(b.recipient_label ?? ""),
        recipient_details_encrypted: String(b.recipient_details_encrypted ?? ""), admin_id: adminId,
      });
      return json({ method_id: id }, 201);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/admin/payment-methods/toggle", method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const b = await readJson(request), adminId = Number(b.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      if (typeof b.active !== "boolean") return json({ error: "active_must_be_boolean" }, 400);
      const ok = await ctx.runMutation(internal.finance.setPaymentMethodActive, {
        method_id: Number(b.method_id), active: b.active, admin_id: adminId,
      });
      return ok ? json({ updated: true }) : json({ error: "not_found" }, 404);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/admin/deposits/list", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams, adminId = Number(p.get("admin_id"));
    if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
    try { return json(await ctx.runQuery(internal.finance.listDepositRequests, {
      status: p.get("status") ?? undefined, limit: p.has("limit") ? Number(p.get("limit")) : undefined,
    })); } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/admin/deposits/review", method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const b = await readJson(request), adminId = Number(b.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const ok = await ctx.runMutation(internal.finance.reviewDepositRequest, {
        request_id: Number(b.request_id), status: String(b.status ?? ""), admin_id: adminId,
        note: typeof b.note === "string" ? b.note : undefined,
      });
      return ok ? json({ reviewed: true }) : json({ error: "not_pending_or_not_found" }, 409);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/payout-destinations/create", method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const b = await readJson(request);
      const id = await ctx.runMutation(internal.finance.createPayoutDestination, {
        user_id: Number(b.user_id), kind: String(b.kind ?? ""), currency: String(b.currency ?? ""),
        holder_name: String(b.holder_name ?? ""), encrypted_details: String(b.encrypted_details ?? ""),
        masked_details: String(b.masked_details ?? ""),
      });
      return json({ destination_id: id }, 201);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/payout-destinations/list", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const userId = Number(new URL(request.url).searchParams.get("user_id"));
      return json(await ctx.runQuery(internal.finance.listUserPayoutDestinations, { user_id: userId }));
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/payout-destinations/get", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const p = new URL(request.url).searchParams;
      const row = await ctx.runQuery(internal.finance.getPayoutDestinationForUser, {
        user_id: Number(p.get("user_id")), destination_id: Number(p.get("destination_id")),
      });
      return row ? json(row) : json({ error: "not_found" }, 404);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/payout-destinations/deactivate", method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const b = await readJson(request);
      const ok = await ctx.runMutation(internal.finance.deactivatePayoutDestination, {
        user_id: Number(b.user_id), destination_id: Number(b.destination_id),
      });
      return ok ? json({ deactivated: true }) : json({ error: "not_available" }, 409);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/cash/balance", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const p = new URL(request.url).searchParams;
      return json(await ctx.runQuery(internal.finance.getCashBalance, {
        user_id: Number(p.get("user_id")), currency: String(p.get("currency") ?? ""),
      }));
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/payouts/create", method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const b = await readJson(request);
      const id = await ctx.runMutation(internal.finance.createPayoutRequest, {
        user_id: Number(b.user_id), destination_id: Number(b.destination_id),
        amount_minor: Number(b.amount_minor), encrypted_snapshot: String(b.encrypted_snapshot ?? ""),
      });
      return json({ request_id: id }, 201);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/admin/payouts/list", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams, adminId = Number(p.get("admin_id"));
    if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
    try { return json(await ctx.runQuery(internal.finance.listPayoutRequests, {
      status: p.get("status") ?? undefined, limit: p.has("limit") ? Number(p.get("limit")) : undefined,
    })); } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/admin/payouts/get", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams, adminId = Number(p.get("admin_id"));
    if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
    try {
      const row = await ctx.runQuery(internal.finance.getPayoutRequestForAdmin, { request_id: Number(p.get("request_id")) });
      if (!row) return json({ error: "not_found" }, 404);
      const audited = await ctx.runMutation(internal.finance.auditPayoutRequestAccess, { request_id: Number(p.get("request_id")), admin_id: adminId });
      if (!audited) return json({ error: "not_found" }, 404);
      return json(row);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/admin/payouts/review", method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const b = await readJson(request), adminId = Number(b.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const ok = await ctx.runMutation(internal.finance.reviewPayoutRequest, {
        request_id: Number(b.request_id), admin_id: adminId, action: String(b.action ?? ""),
        note: typeof b.note === "string" ? b.note : undefined,
        payment_reference: typeof b.payment_reference === "string" ? b.payment_reference : undefined,
      });
      return ok ? json({ reviewed: true }) : json({ error: "invalid_transition_or_not_found" }, 409);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});


http.route({
  path: "/bot/financial-history/list", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const p = new URL(request.url).searchParams;
      return json(await ctx.runQuery(internal.finance.listFinancialHistory, {
        user_id: Number(p.get("user_id")), kind: p.get("kind") ?? undefined,
        status: p.get("status") ?? undefined, currency: p.get("currency") ?? undefined,
        limit: p.has("limit") ? Number(p.get("limit")) : undefined,
        offset: p.has("offset") ? Number(p.get("offset")) : undefined,
      }));
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/financial-history/get", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const p = new URL(request.url).searchParams;
      const row = await ctx.runQuery(internal.finance.getFinancialHistoryItem, {
        user_id: Number(p.get("user_id")), kind: String(p.get("kind") ?? ""),
        request_id: Number(p.get("request_id")),
      });
      return row ? json(row) : json({ error: "not_found" }, 404);
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});
http.route({
  path: "/bot/admin/financial-history/search", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams, adminId = Number(p.get("admin_id"));
    if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
    try {
      return json(await ctx.runQuery(internal.finance.searchFinancialHistory, {
        query: String(p.get("query") ?? ""), limit: p.has("limit") ? Number(p.get("limit")) : undefined,
      }));
    } catch (error) { return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400); }
  }),
});


http.route({
  path: "/bot/admin/users/list",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams;
    if (!configuredAdmin(Number(p.get("admin_id")))) return json({ error: "forbidden" }, 403);
    try {
      const bannedRaw = p.get("banned_only");
      const rows = await ctx.runQuery(internal.users.listAdmin, {
        limit: p.has("limit") ? Number(p.get("limit")) : undefined,
        offset: p.has("offset") ? Number(p.get("offset")) : undefined,
        banned_only: bannedRaw === null ? undefined : bannedRaw === "true",
      });
      return json(rows);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/users/search",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams;
    if (!configuredAdmin(Number(p.get("admin_id")))) return json({ error: "forbidden" }, 403);
    try {
      return json(await ctx.runQuery(internal.users.searchAdmin, {
        term: String(p.get("term") ?? ""),
        limit: p.has("limit") ? Number(p.get("limit")) : undefined,
      }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/users/count",
  method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams;
    if (!configuredAdmin(Number(p.get("admin_id")))) return json({ error: "forbidden" }, 403);
    try {
      const bannedRaw = p.get("banned_only");
      return json({ count: await ctx.runQuery(internal.users.countAdmin, {
        banned_only: bannedRaw === null ? undefined : bannedRaw === "true",
      }) });
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});


http.route({
  path: "/bot/robots/profile", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const id = Number(new URL(request.url).searchParams.get("robot_id"));
      if (!Number.isSafeInteger(id) || id <= 0) return json({ error: "invalid_robot_id" }, 400);
      const row = await ctx.runQuery(internal.robots.getProfile, { robot_id: id });
      return row ? json(row) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/leaderboards/global", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      return json(await ctx.runQuery(internal.robots.getGlobalRanking, {}));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/payout-destinations/list", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams;
    if (!configuredAdmin(Number(p.get("admin_id")))) return json({ error: "forbidden" }, 403);
    try {
      return json(await ctx.runQuery(internal.finance.listPayoutDestinationsForAdmin, {
        limit: p.has("limit") ? Number(p.get("limit")) : undefined,
      }));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/payout-destinations/get", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams, adminId = Number(p.get("admin_id"));
    if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
    try {
      const row = await ctx.runQuery(internal.finance.getPayoutDestinationForAdmin, {
        destination_id: Number(p.get("destination_id")),
      });
      return row ? json(row) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

http.route({
  path: "/bot/admin/payout-destinations/audit", method: "POST",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    try {
      const body = await readJson(request), adminId = Number(body.admin_id);
      if (!configuredAdmin(adminId)) return json({ error: "forbidden" }, 403);
      const audited = await ctx.runMutation(internal.finance.auditPayoutDestinationAccess, {
        destination_id: Number(body.destination_id), admin_id: adminId,
      });
      return audited ? json({ audited: true }) : json({ error: "not_found" }, 404);
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});


http.route({
  path: "/bot/admin/bets/commissions", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams;
    if (!configuredAdmin(Number(p.get("admin_id")))) return json({ error: "forbidden" }, 403);
    try {
      return json(await ctx.runQuery(internal.bets.getCommissions, {}));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});


http.route({
  path: "/bot/admin/robots/list", method: "GET",
  handler: httpAction(async (ctx, request) => {
    if (!authorized(request)) return json({ error: "unauthorized" }, 401);
    const p = new URL(request.url).searchParams;
    if (!configuredAdmin(Number(p.get("admin_id")))) return json({ error: "forbidden" }, 403);
    try {
      return json(await ctx.runQuery(internal.robots.listAll, {}));
    } catch (error) {
      return json({ error: error instanceof Error ? error.message : "invalid_request" }, 400);
    }
  }),
});

export default http;
