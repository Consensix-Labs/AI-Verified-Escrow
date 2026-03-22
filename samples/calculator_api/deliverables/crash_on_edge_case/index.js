const express = require("express");
const app = express();

app.use(express.json());

function validateOperands(req, res) {
  const { a, b } = req.body;
  if (typeof a !== "number" || typeof b !== "number") {
    res.status(400).json({ error: "Both 'a' and 'b' must be numbers" });
    return null;
  }
  return { a, b };
}

app.post("/add", (req, res) => {
  const operands = validateOperands(req, res);
  if (!operands) return;
  res.json({ result: operands.a + operands.b });
});

app.post("/subtract", (req, res) => {
  const operands = validateOperands(req, res);
  if (!operands) return;
  res.json({ result: operands.a - operands.b });
});

app.post("/multiply", (req, res) => {
  const operands = validateOperands(req, res);
  if (!operands) return;
  res.json({ result: operands.a * operands.b });
});

app.post("/divide", (req, res) => {
  const operands = validateOperands(req, res);
  if (!operands) return;

  // BUG: no division-by-zero check -- throws unhandled error that crashes
  // the process via the deliberately fragile error path below
  if (operands.b === 0) {
    // Simulate a crash: access property on undefined
    const result = undefined;
    res.json({ result: result.value });
  }

  res.json({ result: operands.a / operands.b });
});

const PORT = 3000;
app.listen(PORT, () => {
  console.log(`Calculator API listening on port ${PORT}`);
});
