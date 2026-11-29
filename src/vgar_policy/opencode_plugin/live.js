/** One read at a time; disposed views never receive late responses. */
export function watchStats({ read, update, failed, interval = 1000, every = setInterval, cancel = clearInterval }) {
  let stopped = false;
  let pending = false;
  let controller;
  async function tick() {
    if (stopped || pending) return;
    pending = true;
    controller = new AbortController();
    try {
      const report = await read(controller.signal);
      if (!stopped) update(report);
    } catch (error) {
      if (!stopped) failed(error);
    } finally {
      pending = false;
    }
  }
  const timer = every(tick, interval);
  void tick();
  return {
    refresh: tick,
    stop() {
      stopped = true;
      cancel(timer);
      controller?.abort();
    },
  };
}
