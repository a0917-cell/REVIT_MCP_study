import assert from "node:assert/strict";
import { WebSocketServer } from "ws";
import { RevitSocketClient } from "../build/socket.js";

// A timeout only means no reply arrived in time: Revit may still finish the command.
// The error must say so, or a caller may resend a write and create duplicates.
const server = new WebSocketServer({ host: "localhost", port: 0 });
await new Promise((resolve) => server.once("listening", resolve));

const received = [];
server.on("connection", (socket) => {
  socket.on("message", (raw) => {
    const command = JSON.parse(raw.toString());
    received.push(command.CommandName);
    if (command.CommandName === "answered") {
      socket.send(JSON.stringify({ Success: true, Data: {}, RequestId: command.RequestId }));
    }
  });
});

const client = new RevitSocketClient("localhost", server.address().port);
try {
  await client.connect();

  const error = await client.sendCommand("create_door", {}, 200).then(
    () => assert.fail("an unanswered command must reject"),
    (reason) => reason,
  );
  assert.deepEqual(received, ["create_door"], "the command reached the server before the timeout");
  // Skills and docs quote this prefix.
  assert.match(error.message, /^Command timed out/);
  assert.match(error.message, /create_door/, "must name the command");
  assert.match(error.message, /may still have taken effect/, "must not imply the command failed");
  assert.match(error.message, /query the model/i, "must say to check before resending");

  // An answered command is unaffected.
  await client.sendCommand("answered", {}, 2000);
} finally {
  client.disconnect();
  server.close();
}

console.log("socket timeout contract: PASS");
