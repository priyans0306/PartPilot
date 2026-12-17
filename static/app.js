document.addEventListener("DOMContentLoaded", () => {
  const carPicker = document.querySelector("[data-car-picker]");
  if (carPicker) {
    const brandSelect = document.getElementById("car-brand");
    const modelSelect = document.getElementById("car-model");
    const modelPlaceholder = modelSelect.querySelector("option:not([data-brand])");

    const updateModels = () => {
      const brand = brandSelect.value;
      modelSelect.disabled = !brand;
      modelPlaceholder.textContent = brand ? "Choose a model" : "Choose a brand first";
      modelSelect.value = "";
      modelSelect.querySelectorAll("option[data-brand]").forEach((option) => {
        const matches = option.dataset.brand === brand;
        option.hidden = !matches;
        option.disabled = !matches;
      });
    };

    brandSelect.addEventListener("change", updateModels);
    updateModels();
  }

  const locationPicker = document.querySelector("[data-location-picker]");
  if (locationPicker) {
    const stateSelect = locationPicker.querySelector("#dealer-state");
    const citySelect = locationPicker.querySelector("#dealer-city");
    const citiesUrl = locationPicker.dataset.citiesUrl;
    const updateCities = async (keepSelected) => {
      const state = stateSelect.value;
      const selectedCity = keepSelected ? citySelect.value : "";
      citySelect.replaceChildren();
      const allCitiesOption = document.createElement("option");
      allCitiesOption.value = "";
      allCitiesOption.textContent = state ? "All cities" : "Choose a state first";
      citySelect.append(allCitiesOption);
      citySelect.disabled = true;
      if (!state) {
        return;
      }

      allCitiesOption.textContent = "Loading cities…";
      try {
        const response = await fetch(`${citiesUrl}?state=${encodeURIComponent(state)}`);
        if (!response.ok) {
          throw new Error(`City lookup failed with HTTP ${response.status}`);
        }
        const result = await response.json();
        if (!Array.isArray(result.cities)) {
          throw new Error("City lookup returned an invalid response");
        }
        citySelect.replaceChildren();
        const allOption = document.createElement("option");
        allOption.value = "";
        allOption.textContent = "All cities";
        citySelect.append(allOption);
        result.cities.forEach((city) => {
          const option = document.createElement("option");
          option.value = city;
          option.textContent = city;
          citySelect.append(option);
        });
        citySelect.disabled = false;
        if (result.cities.includes(selectedCity)) {
          citySelect.value = selectedCity;
        }
      } catch (error) {
        allCitiesOption.textContent = "Could not load cities; retry by selecting the state again";
        console.error(error);
      }
    };

    stateSelect.addEventListener("change", () => updateCities(false));
    updateCities(true);
  }

  // Restore scroll position after adding a part so the user stays in place on /parts
  const savedScroll = sessionStorage.getItem("partpilot_scroll_y");
  if (savedScroll !== null) {
    sessionStorage.removeItem("partpilot_scroll_y");
    window.scrollTo(0, parseInt(savedScroll, 10) || 0);
  }

  // Cap numeric quantity inputs to the displayed stock maximum
  document.querySelectorAll('input[type="number"][max]').forEach((input) => {
    input.addEventListener("change", () => {
      const maxVal = parseInt(input.getAttribute("max"), 10);
      const minVal = parseInt(input.getAttribute("min") || "1", 10);
      const val = parseInt(input.value, 10);
      if (Number.isNaN(val) || val < minVal) {
        input.value = String(minVal);
      } else if (!Number.isNaN(maxVal) && val > maxVal) {
        input.value = String(maxVal);
      }
    });
  });

  // Prevent double submission on form submit buttons
  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", () => {
      if (form.action && form.action.endsWith("/basket/add")) {
        sessionStorage.setItem("partpilot_scroll_y", String(window.scrollY));
      }
      const buttons = form.querySelectorAll('button[type="submit"]');
      buttons.forEach((btn) => {
        if (!btn.disabled) {
          btn.dataset.originalText = btn.textContent;
          btn.disabled = true;
        }
      });
    });
  });

  // Interactive slot picker on /slots
  const slotPicker = document.querySelector("[data-slot-picker]");
  if (slotPicker) {
    const dateInput = document.getElementById("selected-date");
    const hourInput = document.getElementById("selected-hour");
    const summaryEl = document.getElementById("slot-summary");
    const buttons = slotPicker.querySelectorAll(".slot-btn");
    const dayCards = slotPicker.querySelectorAll("[data-day-card]");

    const pad = (n) => String(n).padStart(2, "0") + ":00";

    buttons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const dayIso = btn.dataset.date;
        const dayLabel = btn.dataset.dayLabel;
        const startHour = parseInt(btn.dataset.hour, 10);

        dateInput.value = dayIso;
        hourInput.value = String(startHour);

        buttons.forEach((b) => {
          b.classList.remove("is-selected");
          b.setAttribute("aria-pressed", "false");
        });
        btn.classList.add("is-selected");
        btn.setAttribute("aria-pressed", "true");

        dayCards.forEach((card) => {
          card.classList.toggle("card-selected", card.dataset.dayCard === dayIso);
        });

        if (summaryEl) {
          summaryEl.textContent = `Selected: ${dayLabel} · ${pad(startHour)}`;
        }
      });
    });
  }
});
