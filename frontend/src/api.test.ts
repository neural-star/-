import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

function workspaceStorage(saved: string | null = null) {
  const storage = { getItem: vi.fn(() => saved), setItem: vi.fn() };
  vi.stubGlobal("localStorage", storage);
  return storage;
}

beforeEach(() => {
  vi.resetModules();
  workspaceStorage();
});
afterEach(() => vi.unstubAllGlobals());

describe("isolated workspace selection", () => {
  it.each([
    [null, "real"],
    ["demo", "demo"],
    ["real", "real"],
    ["unsupported", "real"],
  ])("uses saved %s as workspace %s", async (saved, expected) => {
    workspaceStorage(saved);
    expect((await import("./api")).mode).toBe(expected);
  });

  it("keeps the real workspace usable when browser storage is blocked", async () => {
    const storage = workspaceStorage();
    storage.getItem.mockImplementation(() => {
      throw new Error("browser storage unavailable");
    });
    expect((await import("./api")).mode).toBe("real");
  });

  it("switches workspace before reloading and drops the previous article URL", async () => {
    const storage = workspaceStorage();
    const location = {
      hash: "news/only-in-real-workspace",
      reload: vi.fn(() => {
        expect(storage.setItem).toHaveBeenCalledWith("ni-workspace", "demo");
        expect(location.hash).toBe("dashboard");
      }),
    };
    vi.stubGlobal("location", location);
    (await import("./api")).changeWorkspace("demo");
    expect(location.reload).toHaveBeenCalledTimes(1);
  });

  it("does not pretend to switch if saving the workspace fails", async () => {
    const storage = workspaceStorage();
    storage.setItem.mockImplementation(() => {
      throw new Error("storage write denied");
    });
    const location = { hash: "news/keep-current-article", reload: vi.fn() };
    vi.stubGlobal("location", location);
    const { changeWorkspace } = await import("./api");
    expect(() => changeWorkspace("demo")).toThrow("storage write denied");
    expect(location.hash).toBe("news/keep-current-article");
    expect(location.reload).not.toHaveBeenCalled();
  });
});

describe("same-origin API boundary", () => {
  it("reads data with the selected workspace without a JSON write payload", async () => {
    workspaceStorage("demo");
    const fetch = vi.fn().mockResolvedValue(Response.json({ items: [] }));
    vi.stubGlobal("fetch", fetch);
    const { api } = await import("./api");
    expect(await api("/news")).toEqual({ items: [] });
    expect(fetch).toHaveBeenCalledWith("/api/news", {
      method: "GET",
      headers: { "X-Workspace": "demo" },
    });
  });

  it.each([{}, null, { news_id: "article", symbol: "TEST" }])(
    "writes explicit payload %j as JSON with a workspace header",
    async (payload) => {
      const fetch = vi.fn().mockResolvedValue(Response.json({ saved: true }));
      vi.stubGlobal("fetch", fetch);
      const { api } = await import("./api");
      await api("/predictions", payload);
      expect(fetch).toHaveBeenCalledWith("/api/predictions", {
        method: "POST",
        headers: { "X-Workspace": "real", "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    },
  );

  it("preserves an application error and a safe investigation ID", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          Response.json(
            { detail: "価格データが不足しています。", error_id: "a1b2_safe-ID" },
            { status: 400 },
          ),
        ),
    );
    const { api } = await import("./api");
    await expect(api("/local/analyze", {})).rejects.toThrow(
      "価格データが不足しています。（調査ID: a1b2_safe-ID）",
    );
  });

  it.each([
    null,
    [],
    "PRIVATE_REMOTE_RESPONSE",
    { detail: { private: "PRIVATE_REMOTE_RESPONSE" } },
  ])("does not expose malformed error payload %j", async (payload) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(payload, { status: 502 })));
    const { api } = await import("./api");
    await expect(api("/news")).rejects.toThrow(
      "処理に失敗しました。入力と接続状態を確認してください。",
    );
  });

  it.each(["unsafe\nID", "unsafe/ID", "調査ID", "a".repeat(65), 42])(
    "omits unsafe investigation ID %j",
    async (id) => {
      vi.stubGlobal(
        "fetch",
        vi
          .fn()
          .mockResolvedValue(
            Response.json({ detail: "安全な説明", error_id: id }, { status: 500 }),
          ),
      );
      const { api } = await import("./api");
      await expect(api("/news")).rejects.toThrow(/^安全な説明$/);
    },
  );

  it("replaces transport errors with actionable text without the original secret", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("PRIVATE_NETWORK_DETAILS")));
    const { api } = await import("./api");
    await expect(api("/news")).rejects.toThrow(
      "サーバーに接続できませんでした。起動状態・ネットワーク・Codespacesのポート転送を確認してください。",
    );
  });

  it("explains a login or HTML gateway response instead of showing parser details", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response("<html>PRIVATE_GATEWAY_PAGE</html>", { status: 502 })),
    );
    const { api } = await import("./api");
    await expect(api("/news")).rejects.toThrow(
      "サーバーから期待する応答を受け取れませんでした（HTTP 502）。",
    );
  });
});

describe("financial display boundaries", () => {
  it("distinguishes absent observations from zero, positive and negative returns", async () => {
    const { pct, direction } = await import("./api");
    expect([pct(null), pct(undefined), pct(0), pct(1.25), pct(-2.5)]).toEqual([
      "—",
      "—",
      "0.00%",
      "+1.25%",
      "-2.50%",
    ]);
    expect([direction(null), direction(0), direction(1), direction(-1)]).toEqual([
      "データ不足",
      "中立",
      "上昇方向",
      "下落方向",
    ]);
  });

  it("labels the Japanese date correctly when UTC is still on the previous day", async () => {
    const { stamp } = await import("./api");
    expect(stamp("2026-01-01T18:00:00Z")).toBe("2026/01/02 03:00 JST");
    expect(stamp(null)).toBe("不明");
  });
});
