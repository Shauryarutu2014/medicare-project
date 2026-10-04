(() => {
  "use strict";

  // Search the local herb cards without sending search terms to a server.
  const herbSearch = document.getElementById("herb-search");
  if (herbSearch) {
    const cards = [...document.querySelectorAll(".wellness-herb-card")];
    const count = document.getElementById("herb-count");
    const empty = document.getElementById("herb-empty");
    herbSearch.addEventListener("input", () => {
      const term = herbSearch.value.trim().toLocaleLowerCase();
      let visible = 0;
      cards.forEach(card => {
        const matches = card.dataset.herb.includes(term);
        card.hidden = !matches;
        if (matches) visible++;
      });
      count.textContent = `${visible} ${visible === 1 ? "herb" : "herbs"}`;
      empty.hidden = visible > 0;
    });
  }

  // The optional questionnaire is framed as traditional self-reflection only.
  const doshaArea = document.getElementById("dosha-question-area");
  if (doshaArea) {
    const prompts = [
      { prompt: "Which traditional description feels most familiar in your everyday routine?", choices: [["Vata", "Changeable pace and varied routines"], ["Pitta", "Focused pace and preference for structure"], ["Kapha", "Steady pace and familiar routines"]] },
      { prompt: "Which quality do you most often notice in your general energy?", choices: [["Vata", "Variable"], ["Pitta", "Purposeful"], ["Kapha", "Steady"]] },
      { prompt: "Which traditional description sounds closest to how you approach a new task?", choices: [["Vata", "I may shift between several ideas"], ["Pitta", "I may focus on a clear goal"], ["Kapha", "I may take a measured, consistent approach"]] },
      { prompt: "Which kind of daily rhythm do you tend to prefer?", choices: [["Vata", "Flexibility and variety"], ["Pitta", "A planned routine"], ["Kapha", "A familiar, steady routine"]] },
      { prompt: "Which traditional quality do you find easiest to relate to?", choices: [["Vata", "Light and changeable"], ["Pitta", "Warm and intense"], ["Kapha", "Grounded and stable"]] },
      { prompt: "When learning something new, which approach sounds most like you?", choices: [["Vata", "Explore several topics at once"], ["Pitta", "Work toward a specific outcome"], ["Kapha", "Build familiarity step by step"]] },
      { prompt: "Which of these is most important to remember about this activity?", choices: [["Vata", "It is traditional self-reflection, not a diagnosis"], ["Pitta", "It is traditional self-reflection, not a diagnosis"], ["Kapha", "It is traditional self-reflection, not a diagnosis"]] },
    ];
    const answers = Array(prompts.length).fill(null);
    const previous = document.getElementById("dosha-prev");
    const next = document.getElementById("dosha-next");
    const reset = document.getElementById("dosha-reset");
    const disclaimer = document.getElementById("dosha-result-disclaimer");
    let activeIndex = -1;

    function renderDosha() {
      if (activeIndex < 0) {
        doshaArea.innerHTML = '<p class="dosha-start-copy">No answers are selected until you choose to begin.</p>';
        previous.disabled = true;
        next.textContent = "Begin";
        disclaimer.hidden = true;
        return;
      }
      if (activeIndex >= prompts.length) {
        const scores = { Vata: 0, Pitta: 0, Kapha: 0 };
        answers.forEach(answer => { if (answer) scores[answer]++; });
        const highest = Math.max(...Object.values(scores));
        const leaders = Object.keys(scores).filter(name => scores[name] === highest);
        const message = leaders.length === 1
          ? `Your selections most often matched traditional descriptions associated with ${leaders[0]}.`
          : "Your selections reflected a mix of traditional descriptions rather than one clear theme.";
        doshaArea.innerHTML = "";
        const result = document.createElement("div");
        result.className = "dosha-result";
        const heading = document.createElement("h4");
        heading.textContent = "Your learning reflection";
        const copy = document.createElement("p");
        copy.textContent = message;
        result.append(heading, copy);
        doshaArea.append(result);
        previous.disabled = false;
        next.hidden = true;
        disclaimer.hidden = false;
        return;
      }
      const item = prompts[activeIndex];
      doshaArea.innerHTML = "";
      const heading = document.createElement("h4");
      heading.textContent = `Question ${activeIndex + 1} of ${prompts.length}`;
      const prompt = document.createElement("p");
      prompt.className = "dosha-prompt";
      prompt.textContent = item.prompt;
      const choices = document.createElement("div");
      choices.className = "dosha-choice-grid";
      item.choices.forEach(([name, description]) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = `dosha-choice${answers[activeIndex] === name ? " selected" : ""}`;
        button.setAttribute("aria-pressed", answers[activeIndex] === name ? "true" : "false");
        const strong = document.createElement("strong");
        strong.textContent = name;
        const span = document.createElement("span");
        span.textContent = description;
        button.append(strong, span);
        button.addEventListener("click", () => {
          answers[activeIndex] = name;
          renderDosha();
        });
        choices.append(button);
      });
      doshaArea.append(heading, prompt, choices);
      previous.disabled = activeIndex === 0;
      next.hidden = false;
      next.textContent = activeIndex === prompts.length - 1 ? "See reflection" : "Next question";
      next.disabled = answers[activeIndex] === null;
      disclaimer.hidden = true;
    }

    next.addEventListener("click", () => {
      if (activeIndex < 0) activeIndex = 0;
      else if (activeIndex < prompts.length && answers[activeIndex] !== null) activeIndex++;
      renderDosha();
    });
    previous.addEventListener("click", () => {
      if (activeIndex > 0 && activeIndex <= prompts.length) activeIndex--;
      renderDosha();
    });
    reset.addEventListener("click", () => {
      answers.fill(null);
      activeIndex = -1;
      next.hidden = false;
      renderDosha();
    });
    renderDosha();
  }

  // Panchakarma awareness timeline.
  const timelineButtons = [...document.querySelectorAll(".wellness-timeline-step")];
  const timelinePanel = document.getElementById("timeline-panel");
  timelineButtons.forEach(button => button.addEventListener("click", () => {
    timelineButtons.forEach(item => {
      const active = item === button;
      item.classList.toggle("active", active);
      item.setAttribute("aria-selected", active ? "true" : "false");
    });
    timelinePanel.textContent = button.dataset.detail;
  }));

  // Balanced plate descriptions.
  const plateNotes = {
    vegetables: ["Vegetables", "A range of vegetables can add color and variety. Choose types and preparations that fit your preferences and needs."],
    fruits: ["Fruits", "Whole fruit can be one flexible part of a varied meal pattern. Consider personal needs and any professional advice."],
    grains: ["Whole grains", "Rice, roti, millet, oats, and other grains can be selected to suit your food culture and preferences."],
    protein: ["Protein foods", "Dal, beans, chickpeas, eggs, fish, and other suitable choices can contribute protein to meals."],
    fats: ["Healthy fats", "Nuts, seeds, and cooking oils are examples of fat sources. Individual needs and allergies vary."],
  };
  const plateTitle = document.getElementById("plate-title");
  if (plateTitle) {
    document.querySelectorAll(".wellness-plate [data-food]").forEach(button => {
      button.addEventListener("click", () => {
        document.querySelectorAll(".wellness-plate [data-food]").forEach(item => item.classList.toggle("selected", item === button));
        const [title, description] = plateNotes[button.dataset.food];
        plateTitle.textContent = title;
        document.getElementById("plate-description").textContent = description;
      });
    });
  }

  // Meal planner cycles through flexible examples for the selected meal.
  const mealTabs = [...document.querySelectorAll(".wellness-meal-tabs [data-meal]")];
  if (mealTabs.length) {
    const meals = {
      breakfast: [
        ["Vegetable poha", "Poha with vegetables and a side of fruit or another suitable protein food."],
        ["Idli with sambar", "Idli with sambar and a vegetable side, with additions that suit your preferences."],
        ["Vegetable upma", "Upma with vegetables and fruit or another suitable accompaniment."],
        ["Vegetable paratha", "A vegetable paratha with curd or a suitable alternative, if it fits your needs."],
      ],
      lunch: [
        ["Dal, roti & vegetables", "Dal with roti, cooked vegetables, and salad or fruit where suitable."],
        ["Rice, beans & vegetables", "Rice with beans or dal, a vegetable dish, and curd or a suitable alternative."],
        ["A flexible thali", "Choose a grain, pulses or another protein food, vegetables, and an accompaniment that suits you."],
      ],
      snacks: [
        ["Fruit and nuts", "A piece of fruit with nuts or seeds if suitable for you."],
        ["Roasted legumes", "Roasted chickpeas or another legume with water or an unsweetened drink."],
        ["Vegetable snack", "Seasonal vegetables with a suitable dip or another accompaniment."],
      ],
      dinner: [
        ["Roti, dal & vegetables", "Roti with dal or beans and a variety of vegetables."],
        ["Rice with vegetables and protein", "Rice with vegetables and a suitable protein food such as pulses, eggs, or fish."],
        ["A simple mixed meal", "Combine grains, vegetables, and a protein food in portions that suit your needs."],
      ],
    };
    const indices = Object.fromEntries(Object.keys(meals).map(key => [key, 0]));
    let selectedMeal = "breakfast";
    const showMeal = () => {
      const [title, description] = meals[selectedMeal][indices[selectedMeal] % meals[selectedMeal].length];
      document.getElementById("meal-label").textContent = `${selectedMeal === "snacks" ? "HEALTHY SNACK" : selectedMeal.toUpperCase()} IDEA`;
      document.getElementById("meal-title").textContent = title;
      document.getElementById("meal-description").textContent = description;
    };
    mealTabs.forEach(button => button.addEventListener("click", () => {
      selectedMeal = button.dataset.meal;
      mealTabs.forEach(item => {
        const active = item === button;
        item.classList.toggle("active", active);
        item.setAttribute("aria-selected", active ? "true" : "false");
      });
      showMeal();
    }));
    document.getElementById("meal-next").addEventListener("click", () => {
      indices[selectedMeal]++;
      showMeal();
    });
  }

  // Multiple-choice educational quiz with per-answer explanations and final score.
  const quizDataNode = document.getElementById("quiz-data");
  if (quizDataNode) {
    const questions = JSON.parse(quizDataNode.textContent);
    const startButton = document.getElementById("quiz-start");
    if (questions.length && startButton) {
      const stage = document.getElementById("quiz-stage");
      const controls = document.getElementById("quiz-controls");
      const restartRow = document.getElementById("quiz-restart-row");
      const previous = document.getElementById("quiz-previous");
      const next = document.getElementById("quiz-next");
      const progressText = document.getElementById("quiz-progress-text");
      const progressBar = document.getElementById("quiz-progress-bar");
      const progress = document.querySelector(".wellness-progress");
      let current = 0;
      let answers = Array(questions.length).fill(null);
      let started = false;

      function setProgress(value) {
        progress.setAttribute("aria-valuenow", String(value));
        progressBar.style.width = `${questions.length ? value / questions.length * 100 : 0}%`;
      }

      function showQuestion() {
        const item = questions[current];
        stage.replaceChildren();
        const heading = document.createElement("h2");
        heading.className = "wellness-question-title";
        heading.textContent = item.question;
        const choices = document.createElement("div");
        choices.className = "wellness-answer-list";
        const groupName = `quiz-answer-${current}`;
        item.options.forEach((option, index) => {
          const label = document.createElement("label");
          label.className = `wellness-answer${answers[current] === index ? " selected" : ""}`;
          const input = document.createElement("input");
          input.type = "radio";
          input.name = groupName;
          input.value = String(index);
          input.checked = answers[current] === index;
          input.addEventListener("change", () => {
            answers[current] = index;
            [...choices.children].forEach((child, childIndex) => child.classList.toggle("selected", childIndex === index));
            next.disabled = false;
            feedback.hidden = false;
            feedback.classList.toggle("correct", index === item.correct_index);
            feedback.classList.toggle("incorrect", index !== item.correct_index);
            feedback.textContent = `${index === item.correct_index ? "Correct. " : "Review. "}${item.explanation}`;
          });
          const text = document.createElement("span");
          text.textContent = option;
          label.append(input, text);
          choices.append(label);
        });
        const feedback = document.createElement("div");
        feedback.className = `wellness-answer-feedback${answers[current] === null ? "" : (answers[current] === item.correct_index ? " correct" : " incorrect")}`;
        feedback.setAttribute("role", "status");
        feedback.hidden = answers[current] === null;
        if (answers[current] !== null) feedback.textContent = `${answers[current] === item.correct_index ? "Correct. " : "Review. "}${item.explanation}`;
        stage.append(heading, choices, feedback);
        progressText.textContent = `Question ${current + 1} of ${questions.length}`;
        setProgress(answers.filter(answer => answer !== null).length);
        previous.disabled = current === 0;
        next.disabled = answers[current] === null;
        next.textContent = current === questions.length - 1 ? "See your score →" : "Next question →";
      }

      function showResults() {
        const score = answers.reduce((sum, answer, index) => sum + (answer === questions[index].correct_index ? 1 : 0), 0);
        stage.replaceChildren();
        const heading = document.createElement("h2");
        heading.className = "wellness-results-title";
        heading.textContent = "Quiz complete";
        const result = document.createElement("div");
        result.className = "wellness-score";
        result.textContent = `${score} / ${questions.length}`;
        const message = document.createElement("p");
        message.className = "wellness-score-copy";
        message.textContent = "Your score reflects this learning quiz only; it is not a health assessment.";
        const review = document.createElement("div");
        review.className = "wellness-review-list";
        questions.forEach((item, index) => {
          const detail = document.createElement("details");
          detail.className = "wellness-review-item";
          const summary = document.createElement("summary");
          summary.textContent = `${answers[index] === item.correct_index ? "✓ " : "↻ "}Question ${index + 1}: ${item.question}`;
          const response = document.createElement("p");
          response.textContent = `Correct answer: ${item.options[item.correct_index]}. ${item.explanation}`;
          detail.append(summary, response);
          review.append(detail);
        });
        stage.append(heading, result, message, review);
        controls.hidden = true;
        restartRow.hidden = false;
        progressText.textContent = `Completed · ${questions.length} questions`;
        setProgress(questions.length);
      }

      startButton.addEventListener("click", () => {
        started = true;
        current = 0;
        controls.hidden = false;
        stage.replaceChildren();
        showQuestion();
      });
      previous.addEventListener("click", () => {
        if (current > 0) {
          current--;
          showQuestion();
        }
      });
      next.addEventListener("click", () => {
        if (answers[current] === null) return;
        if (current === questions.length - 1) showResults();
        else {
          current++;
          showQuestion();
        }
      });
      document.getElementById("quiz-restart").addEventListener("click", () => {
        current = 0;
        answers = Array(questions.length).fill(null);
        started = false;
        controls.hidden = true;
        restartRow.hidden = true;
        progressText.textContent = `Ready · ${questions.length} questions`;
        setProgress(0);
        stage.innerHTML = '<div class="wellness-quiz-welcome"><span aria-hidden="true">✨</span><h2>Ready to explore?</h2><p>Read each explanation to review the topic as you go.</p><button type="button" class="wellness-button" id="quiz-start">Start quiz <span aria-hidden="true">→</span></button></div>';
        stage.querySelector("#quiz-start").addEventListener("click", () => {
          started = true;
          controls.hidden = false;
          stage.replaceChildren();
          showQuestion();
        });
      });
      void started;
    }
  }
})();