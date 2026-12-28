import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { VERBATIM_DISCLAIMER } from "../api";
import { MethodsPage, PricingPage, TermsPage } from "../pages/PublicPages";

globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
  const url = String(input);
  if (url.includes("/api/v1/methods")) {
    return new Response(
      JSON.stringify({
        status: "Pending validation",
        thresholds: { accuracy: 0.8, faithfulness: 1.0, consistency: 0.85, disparity_pp: 10, min_segment_rows: 30, contradiction_pair_cap: 10 },
        grade_bands: [{ grade: "A", min_pct: 90 }, { grade: "B", min_pct: 80 }],
        frameworks: [{ name: "NIST AI RMF", url: "https://www.nist.gov/itl/ai-risk-management-framework", relevance: "Risk framework" }],
        validation_artifact: { status: "Pending validation", checks: { accuracy: { status: "Pending validation", sample_count: 0, agreement: null, false_pass_rate: null, false_fail_rate: null } } },
      }),
      { status: 200 }
    );
  }
  return new Response(
    JSON.stringify({
      note: "Future customer plans only.",
      local_simulation_enabled: true,
      plans: [{ id: "free", name: "Free", price_display: "$0", cadence: "per month", limits: "50 rows", note: "No disparity", stripe_test_link: null }],
      addons: [{ name: "Usage packs", price_display: "Price unset" }],
    }),
    { status: 200 }
  );
}) as typeof fetch;

describe("Veridex public pages", () => {
  it("shows Terms page with mandatory verbatim disclaimer", () => {
    render(
      <MemoryRouter>
        <TermsPage />
      </MemoryRouter>
    );
    expect(screen.getByText(VERBATIM_DISCLAIMER)).toBeInTheDocument();
  });

  it("shows Methods page as Pending validation", async () => {
    render(
      <MemoryRouter>
        <MethodsPage />
      </MemoryRouter>
    );
    expect(await screen.findByText(/Pending validation/i)).toBeInTheDocument();
  });

  it("shows Pricing page with Free plan", async () => {
    render(
      <MemoryRouter>
        <PricingPage user={null} onRefresh={async () => {}} />
      </MemoryRouter>
    );
    expect(await screen.findByText("$0")).toBeInTheDocument();
    expect(screen.getByText(/Price unset/i)).toBeInTheDocument();
  });
});
