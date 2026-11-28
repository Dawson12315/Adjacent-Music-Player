import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { theming, health } = vi.hoisted(() => ({
  health: { apiVersion: 20 },
  theming: {
    theme: { id: "halloween", name: "Halloween", kind: "holiday", dress: "witch" },
    prefs: { theme: "ember", seasonal: true, southern: false },
    calendarTheme: { id: "halloween", name: "Halloween" },
    setPreferences: vi.fn(() => Promise.resolve({})),
    decor: { enabled: true, setEnabled: vi.fn() },
  },
}));
vi.mock("../../contexts/ThemeContext", () => ({ ThemeContext: { Provider: ({ children }) => children }, useTheme: () => theming }));
vi.mock("../../services/healthService", () => ({ getHealth: vi.fn(() => Promise.resolve({ apiVersion: health.apiVersion, capabilities: [] })) }));

import { AppearancePanel } from "./AppearancePanel";

beforeEach(() => {
  theming.setPreferences.mockClear();
  theming.decor = { enabled: true, setEnabled: vi.fn() };
  health.apiVersion = 20;
});

const swatchCount = () =>
  screen
    .getAllByRole("button")
    .filter((button) => button.classList.contains("theme-swatch")).length;

describe("Settings → Appearance", () => {
  it("shows the twenty-four, marks the pick, and saves a new one through the account", async () => {
    render(<AppearancePanel />);
    await waitFor(() => expect(swatchCount()).toBe(24));
    expect(screen.queryByText(/need a newer server/)).toBeNull();
    expect(screen.getByRole("button", { name: /^Garnet/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Duck Day, 13 Jan/ })).toBeInTheDocument();
    // A day that moves is labelled with its coming dates.
    expect(screen.getByRole("button", { name: /^Lunar New Year, \d+ (Jan|Feb) – \d+ (Jan|Feb)/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Ember/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /^Halloween, 24 Oct – 31 Oct/ })).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(screen.getByRole("button", { name: /^Rosewood/ }));
    await waitFor(() => expect(theming.setPreferences).toHaveBeenCalledWith({ theme: "rosewood" }));
  });

  it("offers an older server the first thirteen and says there are more", async () => {
    health.apiVersion = 19;
    render(<AppearancePanel />);
    await waitFor(() => expect(screen.getByText(/11 more looks need a newer server/)).toBeInTheDocument());
    expect(swatchCount()).toBe(13);
    expect(screen.queryByRole("button", { name: /^Garnet/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^St Patrick's/ })).toBeNull();
    // Spring is one of the first thirteen: its new colour needs nothing newer.
    expect(screen.getByRole("button", { name: /^Spring/ })).toBeInTheDocument();
  });

  it("switches the seasons and the hemisphere, and says what is worn", async () => {
    render(<AppearancePanel />);
    const follow = screen.getByRole("switch", { name: "Follow the seasons" });
    expect(follow).toHaveAttribute("aria-checked", "true");
    fireEvent.click(follow);
    await waitFor(() => expect(theming.setPreferences).toHaveBeenCalledWith({ seasonal: false }));
    // One save at a time: the second switch waits for the first to land.
    await waitFor(() => expect(screen.getByRole("switch", { name: "Seasons as in the southern hemisphere" })).not.toBeDisabled());
    fireEvent.click(screen.getByRole("switch", { name: "Seasons as in the southern hemisphere" }));
    await waitFor(() => expect(theming.setPreferences).toHaveBeenCalledWith({ southern: true }));
    expect(screen.getByText(/Wearing/).textContent).toContain("Halloween for the season, over Ember");
    expect(screen.getByText(/Right now the calendar would wear/).textContent).toContain("Halloween");
  });
  it("switches the seasonal decorations for this browser, without touching the account", () => {
    const { unmount } = render(<AppearancePanel />);
    const decorations = screen.getByRole("switch", { name: "Seasonal decorations" });
    expect(decorations).toHaveAttribute("aria-checked", "true");
    fireEvent.click(decorations);
    expect(theming.decor.setEnabled).toHaveBeenCalledWith(false);
    expect(theming.setPreferences).not.toHaveBeenCalled();
    unmount();

    theming.decor = { enabled: false, setEnabled: vi.fn() };
    render(<AppearancePanel />);
    const off = screen.getByRole("switch", { name: "Seasonal decorations" });
    expect(off).toHaveAttribute("aria-checked", "false");
    fireEvent.click(off);
    expect(theming.decor.setEnabled).toHaveBeenCalledWith(true);
  });
});
