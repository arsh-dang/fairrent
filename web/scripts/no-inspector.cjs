// Next's development server has a route that opens the Node inspector for whoever asks, before
// our Host check runs. Nobody here needs it, so opening it does nothing (ADR-0019).
require("node:inspector").open = () => {};
