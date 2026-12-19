// GET only. Keep the deadline active through body consumption and never
// replay a mutation or retry a permission failure.
export async function readJson(url: string, init: RequestInit = {}) {
  for (let attempt = 0; ; attempt++) {
    init.signal?.throwIfAborted();
    const controller = new AbortController();
    const cancel = () => controller.abort();
    init.signal?.addEventListener("abort", cancel);
    const timer = setTimeout(cancel, 10000);
    try {
      const response = await fetch(url, {
        ...init, method: "GET", signal: controller.signal,
        credentials: "include", cache: "no-store",
      });
      if (attempt === 0 && [500, 502, 503, 504].includes(response.status)) {
        await response.body?.cancel();
      } else {
        const body = await response.json().catch((error) => {
          if (response.ok) throw error;
          return {};
        });
        return { response, body };
      }
    } catch (error) {
      init.signal?.throwIfAborted();
      if (attempt || (!(error instanceof TypeError) && !controller.signal.aborted)) {
        if (controller.signal.aborted) throw new Error("Request timed out. Please retry.");
        throw error;
      }
    } finally {
      clearTimeout(timer);
      init.signal?.removeEventListener("abort", cancel);
    }
    await new Promise(resolve => setTimeout(resolve, 250 * 2 ** attempt + Math.random() * 150));
  }
}
