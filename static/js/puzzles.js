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

  var jumble = document.querySelector(".jumble-puzzle");
  if (jumble) {
    var jumbleRows = Array.from(jumble.querySelectorAll(".jumble-entry"));
    var finalInput = jumble.querySelector(".jumble-final-input");
    var jumbleStatus = jumble.querySelector(".jumble-status");
    var finalAnswer = jumble.dataset.answer || "";

    function normalized(value) { return value.toUpperCase().replace(/[^A-Z]/g, ""); }
    function updateMarkedLetters() {
      jumbleRows.forEach(function (row) {
        var answer = row.querySelector(".jumble-word-input").value;
        var position = Number(row.dataset.markedPosition) - 1;
        var mark = row.querySelector(".jumble-marked-letter");
        var normalizedAnswer = normalized(answer);
        mark.textContent = normalizedAnswer === row.dataset.answer ? normalizedAnswer.charAt(position) : "_";
      });
      jumbleStatus.textContent = "";
    }
    jumbleRows.forEach(function (row) {
      row.querySelector(".jumble-word-input").addEventListener("input", updateMarkedLetters);
    });
    finalInput.addEventListener("input", function () { finalInput.value = normalized(finalInput.value); jumbleStatus.textContent = ""; });
    jumble.querySelectorAll("[data-jumble-action]").forEach(function (button) {
      button.addEventListener("click", function () {
        var action = button.dataset.jumbleAction;
        if (action === "reset") {
          jumbleRows.forEach(function (row) { row.querySelector(".jumble-word-input").value = ""; });
          finalInput.value = "";
          updateMarkedLetters();
          jumbleStatus.textContent = "The jumble has been cleared.";
        } else if (action === "reveal") {
          jumbleRows.forEach(function (row) { row.querySelector(".jumble-word-input").value = row.dataset.answer; });
          finalInput.value = finalAnswer;
          updateMarkedLetters();
          jumbleStatus.textContent = "Solution revealed.";
        } else {
          var rowsCorrect = jumbleRows.every(function (row) {
            return normalized(row.querySelector(".jumble-word-input").value) === row.dataset.answer;
          });
          var finalCorrect = normalized(finalInput.value) === finalAnswer;
          jumbleStatus.textContent = rowsCorrect && finalCorrect
            ? "Correct — scrambled and solved!"
            : "Not quite yet. Check each clue and the final word.";
        }
      });
    });
  }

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
