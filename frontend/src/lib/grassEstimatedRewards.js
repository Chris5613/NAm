// Historical Stage 2 desktop conversion: 0.0049 USDC per network point × 5.
// This is a display-only estimate, never an accounting or balance input.
export const GRASS_ESTIMATED_USD_PER_POINT = 0.0245;

export function estimatedGrassNetworkReward(networkPoints) {
  if (typeof networkPoints !== "number" || !Number.isFinite(networkPoints) || networkPoints < 0) return null;
  return networkPoints * GRASS_ESTIMATED_USD_PER_POINT;
}
