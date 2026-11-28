import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const TRACKS = Array.from({ length: 12 }, (_, i) => ({
  id: i + 1,
  title: `Song ${i + 1}`,
  artist: "Someone",
  album: "Somewhere",
}));

const home = {
  recentlyPlayed: [],
  topPlayed: [],
  topGenres: [],
  forYou: TRACKS,
  isLoading: false,
  isLoadingForYou: true,
  refreshForYou: vi.fn(),
};

vi.mock("./useHomeData", () => ({
  useHomeData: () => home,
  getGreeting: () => "Good morning",
}));
vi.mock("../../contexts/AuthContext", () => ({ useAuth: () => ({ currentUser: { username: "listener" } }) }));
vi.mock("../../contexts/LibraryContext", () => ({
  useLibrary: () => ({ playlists: [], albumArtworkMap: {}, artists: [], albums: [], trackCount: 0 }),
}));
const player = { playTrack: vi.fn(), playStation: vi.fn() };
vi.mock("../../contexts/PlayerContext", () => ({ usePlayer: () => player }));
const navigateMock = vi.hoisted(() => vi.fn());
vi.mock("react-router-dom", async (importOriginal) => ({ ...(await importOriginal()), useNavigate: () => navigateMock }));

import { HomeView } from "./HomeView";
import { ThemeContext } from "../../contexts/ThemeContext";

function renderHome(theming = null) {
  return render(
    <ThemeContext.Provider value={theming}>
      <MemoryRouter>
        <HomeView />
      </MemoryRouter>
    </ThemeContext.Provider>,
  );
}

describe("the For you rail while it reshuffles", () => {
  it("keeps the twelve cards on screen, dimmed, and says what is happening", () => {
    home.isLoadingForYou = true;
    home.forYou = TRACKS;
    renderHome();

    expect(screen.getByText("Song 1")).toBeInTheDocument();
    expect(screen.getByText("Song 12")).toBeInTheDocument();
    expect(screen.getByText("Picking new songs…")).toBeInTheDocument();
    const scroller = screen.getByText("Song 1").closest(".rail__scroller");
    expect(scroller).toHaveClass("rail__scroller--refreshing");
    expect(scroller).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("button", { name: "Refresh recommendations" })).toBeDisabled();
  });

  it("stays on the page with a message when the answer is empty", () => {
    home.isLoadingForYou = false;
    home.forYou = [];
    renderHome();

    expect(screen.getByText("For you")).toBeInTheDocument();
    expect(screen.getByText(/Nothing new to suggest yet/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh recommendations" })).toBeEnabled();
  });

  it("shows the real cards, untouched, once the answer lands", () => {
    home.isLoadingForYou = false;
    home.forYou = TRACKS;
    renderHome();

    const scroller = screen.getByText("Song 1").closest(".rail__scroller");
    expect(scroller).not.toHaveClass("rail__scroller--refreshing");
    expect(screen.queryByText("Picking new songs…")).not.toBeInTheDocument();
  });
});

describe("the Recent stations rail", () => {
  it("lists the stations played lately and plays one on a click", () => {
    home.isLoadingForYou = false;
    home.forYou = [];
    home.stations = [
      { id: 4, name: "Fen radio", seed_type: "artist", artwork_path: null },
      { id: 5, name: "Blue Harbour radio", seed_type: "album", artwork_path: "/uploads/bh.jpg" },
    ];
    renderHome();

    expect(screen.getByText("Recent stations")).toBeInTheDocument();
    expect(screen.getByText("Artist radio")).toBeInTheDocument();
    expect(screen.getByText("Album radio")).toBeInTheDocument();
    // A card opens the station's page; nothing plays until Play or a track is pressed there.
    screen.getByRole("button", { name: "Open Fen radio" }).click();
    expect(player.playStation).not.toHaveBeenCalled();
    expect(navigateMock).toHaveBeenCalledWith("/radio/4");
  });

  it("is absent until a station has been played", () => {
    home.stations = [];
    renderHome();
    expect(screen.queryByText("Recent stations")).not.toBeInTheDocument();
  });
});

describe("the season on Home", () => {
  const wearing = (id, enabled = true) => ({ theme: { id }, decor: { enabled } });
  const seasonal = (container) => [...container.querySelectorAll("[data-season]")].map((node) => node.dataset.season);

  it("rests a piece on the first For you cover and gives the rail headroom for it", () => {
    home.isLoadingForYou = false;
    home.forYou = TRACKS;
    home.recentlyPlayed = TRACKS.slice(0, 3);
    const { container } = renderHome(wearing("winter"));

    const forYou = [...container.querySelectorAll(".rail")].find((rail) => rail.textContent.includes("For you"));
    const first = forYou.querySelector(".entity-card");
    expect(first).toHaveTextContent("Song 1");
    expect(first.querySelector("[data-season=corner]")).not.toBeNull();
    expect(first.closest(".rail__scroller")).toHaveClass("rail__scroller--decorated");
    // One cover only, the season's piece where the title's icon was, and no ghost outside Halloween.
    expect(seasonal(container)).toEqual(["glyph", "corner"]);
    // The card is still the button it was.
    expect(first.tagName).toBe("BUTTON");
    home.recentlyPlayed = [];
  });

  it("lets a duck ghost peek over the first cover of Jump back in on Halloween", () => {
    home.forYou = TRACKS;
    home.recentlyPlayed = TRACKS.slice(0, 3);
    const { container } = renderHome(wearing("halloween"));
    expect(seasonal(container)).toEqual(["glyph", "corner", "ghost"]);
    const rails = [...container.querySelectorAll(".rail")];
    const jumpBackIn = rails.find((rail) => rail.textContent.includes("Jump back in"));
    expect(jumpBackIn.querySelector(".entity-card [data-season=ghost]")).not.toBeNull();
    home.recentlyPlayed = [];
  });

  it("leaves Home as it was for a year-round colour, with decorations off, or with no theme at all", () => {
    home.forYou = TRACKS;
    for (const theming of [wearing("garnet"), wearing("winter", false), null]) {
      const { container, unmount } = renderHome(theming);
      expect(seasonal(container)).toEqual([]);
      expect(container.querySelector(".rail__scroller--decorated")).toBeNull();
      expect(container.querySelector(".entity-card__art-wrap")).toBeNull();
      unmount();
    }
  });
});
