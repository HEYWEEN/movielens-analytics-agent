// The parent validates every request and owns the dataset, artifacts and API key.
async function* messages() {
  const stream = Deno.stdin.readable.pipeThrough(new TextDecoderStream());
  let pending = "";
  for await (const part of stream) {
    pending += part;
    let end: number;
    while ((end = pending.indexOf("\n")) >= 0) {
      yield JSON.parse(pending.slice(0, end));
      pending = pending.slice(end + 1);
    }
  }
}

const input = messages();
const send = (message: unknown) => console.log(JSON.stringify(message));

async function evaluate(genre: string) {
  send({ call: genre });
  const { value, done } = await input.next();
  if (done) throw new Error("Tool response missing");
  return value;
}

try {
  const { code, genres } = (await input.next()).value;
  const source = "export default async function(evaluate, genres) {\n{\n" + code + "\n}\n}";
  const program = await import("data:application/typescript," + encodeURIComponent(source));
  const rows = await program.default(evaluate, genres);
  send({ rows });
} catch (error) {
  send({ error: String(error).slice(0, 500) });
  Deno.exitCode = 1;
}
