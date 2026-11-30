(function () {
  "use strict";

  document.querySelectorAll("[data-reveal]").forEach(function (button) {
    button.addEventListener("click", function () {
      var target = document.getElementById(button.dataset.reveal);
      if (!target) return;
      target.hidden = !target.hidden;
      button.textContent = target.hidden ? "Reveal solution" : "Hide solution";
    });
  });

  var puzzle = document.querySelector(".cryptogram-puzzle");
  if (!puzzle) return;
  var inputs = Array.from(puzzle.querySelectorAll("[data-cipher]"));
  var status = puzzle.querySelector(".crypto-status");
  var answer = puzzle.dataset.answer || "";

  function matching(cipher) {
    return inputs.filter(function (input) { return input.dataset.cipher === cipher; });
  }

  inputs.forEach(function (input) {
    input.addEventListener("input", function () {
      var value = input.value.toUpperCase().replace(/[^A-Z]/g, "").slice(0, 1);
      matching(input.dataset.cipher).forEach(function (peer) { peer.value = value; });
      status.textContent = "";
    });
  });

  function fillAnswer() {
    var letters = Array.from(answer).filter(function (char) { return /[A-Z]/.test(char); });
    inputs.forEach(function (input, index) { input.value = letters[index] || ""; });
  }

  puzzle.querySelectorAll("[data-crypto-action]").forEach(function (button) {
    button.addEventListener("click", function () {
      var action = button.dataset.cryptoAction;
      if (action === "hint") {
        matching(puzzle.dataset.hintCipher).forEach(function (input) { input.value = puzzle.dataset.hintPlain; });
        status.textContent = "One letter has been filled in.";
      } else if (action === "reset") {
        inputs.forEach(function (input) { input.value = ""; });
        status.textContent = "The grid has been cleared.";
        puzzle.querySelector(".crypto-answer").hidden = true;
      } else if (action === "reveal") {
        fillAnswer();
        puzzle.querySelector(".crypto-answer").hidden = false;
        status.textContent = "Solution revealed.";
      } else if (action === "check") {
        var letters = Array.from(answer).filter(function (char) { return /[A-Z]/.test(char); });
        var complete = inputs.every(function (input) { return input.value; });
        var correct = inputs.every(function (input, index) { return input.value === letters[index]; });
        status.textContent = correct ? "Correct — puzzle solved." : (complete ? "Not quite. Check the letter pattern." : "Keep going — some letters are still blank.");
      }
    });
  });
}());
