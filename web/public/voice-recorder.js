/* The sound of the microphone, handed to the page in pieces as it comes (src/voice/microphone.ts).
 * A worklet is a file of its own: the browser runs it beside the page. */
registerProcessor(
  "puck-recorder",
  class extends AudioWorkletProcessor {
    process(inputs) {
      const channel = inputs[0] && inputs[0][0];
      if (channel && channel.length) {
        const piece = channel.slice();
        this.port.postMessage(piece, [piece.buffer]);
      }
      return true;
    }
  },
);
