import { api } from "./apiClient";
import { localStorage as storage } from "./localStorage";
import { applyKryptexExtensionPayload } from "./kryptexExtensionSync";

jest.mock("./apiClient", () => ({ api: { post: jest.fn() } }));
jest.mock("./localStorage", () => ({
  localStorage: {
    getKryptexConfig: jest.fn(),
    getKryptexExtension: jest.fn(),
    setKryptexExtension: jest.fn(),
  },
}));

const earnings = {
  daily_sats: { "2026-12-02": 2000 },
  daily_usd: { "2026-12-02": 1.8 },
};

beforeEach(() => {
  jest.resetAllMocks();
  api.post.mockResolvedValue({});
});

test("uploads account earnings when the browser has no desktop configuration", async () => {
  const machine = { id: "chart-browser" };
  const result = await applyKryptexExtensionPayload({ machine, earnings, reachable: false });

  expect(result.applied).toBe(true);
  expect(api.post).toHaveBeenCalledWith("/api/project-tracking/kryptex/machine",
    expect.objectContaining({ machine, earnings, status: null }));
});

test("uploads earnings without reviving cached telemetry from an offline PC", async () => {
  storage.getKryptexConfig.mockReturnValue({ enabled: true });
  await applyKryptexExtensionPayload({
    machine: { id: "offline-pc" }, reachable: false, earnings,
    local_status: { balance_usd: 30, profitability_usd_day: 4 },
  });

  expect(api.post).toHaveBeenCalledWith("/api/project-tracking/kryptex/machine",
    expect.objectContaining({ earnings, status: null }));
});

test("respects disabled automatic extension sync", async () => {
  storage.getKryptexExtension.mockReturnValue({ auto_sync_enabled: false });
  const result = await applyKryptexExtensionPayload({ earnings });

  expect(result.reason).toBe("auto_sync_off");
  expect(api.post).not.toHaveBeenCalled();
});
