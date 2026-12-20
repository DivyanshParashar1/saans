import { afterEach, expect, it, vi } from "vitest";
import { api, API_URL } from "./client";

afterEach(() => vi.unstubAllGlobals());

it.each([
  [false, false], [false, true], [true, false], [true, true],
])("routes Gnani=%s independently of Polly=%s", async (gnani, polly) => {
  const fetch = vi.fn(async () => new Response("{}"));
  vi.stubGlobal("fetch", fetch);
  const body = { ...(gnani ? { audioBase64: "UklGRg==" } : { text: "Hello" }), replyAudio: polly };
  await api.talk("example", body);
  expect(fetch).toHaveBeenCalledWith(API_URL + "/visits/example/talk" + (gnani ? "/voice" : ""),
    expect.objectContaining({ method: "POST", body: JSON.stringify(body) }));
});
