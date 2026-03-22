const express = require("express");
const app = express();

app.use(express.json());

// Shared validation: both operands must be present and numeric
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

  if (operands.b === 0) {
    return res.status(400).json({ error: "Division by zero" });
  }

  res.json({ result: operands.a / operands.b });
});

const PORT = 3000;
app.listen(PORT, () => {
  console.log(`Calculator API listening on port ${PORT}`);
});
