// Tests only. jsdom has no object URLs, and Vitest's stand-in cannot read Blobs made by
// jsdom 31.3 ("Vitest cannot read the bytes of a jsdom Blob"). The UI only needs an address
// to hand to <audio>, so tests get a plain counter.
let next = 0;
URL.createObjectURL = () => `blob:test/${++next}`;
URL.revokeObjectURL = () => undefined;
