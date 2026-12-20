(function () {
  "use strict";

  const authSection = document.getElementById("rider-auth-section");
  const dashSection = document.getElementById("rider-dashboard-section");
  const loginForm = document.getElementById("rider-login-form");
  const registerForm = document.getElementById("rider-register-form");
  const switchToRegisterBtn = document.getElementById("switch-to-register-btn");
  const switchToLoginBtn = document.getElementById("switch-to-login-btn");
  const loginErrorMsg = document.getElementById("login-error-msg");
  const registerErrorMsg = document.getElementById("register-error-msg");

  const dashRiderName = document.getElementById("dash-rider-name");
  const dashRiderBike = document.getElementById("dash-rider-bike");
  const onlineToggle = document.getElementById("rider-online-toggle");
  const onlineStatusText = document.getElementById("online-status-text");
  const gpsStatusLabel = document.getElementById("gps-status-label");
  const forceGpsBtn = document.getElementById("force-gps-btn");
  const logoutBtn = document.getElementById("rider-logout-btn");

  const activeJobBox = document.getElementById("rider-active-job-box");
  const activeJobCode = document.getElementById("active-job-code");
  const activeJobTitle = document.getElementById("active-job-title");
  const activeJobFare = document.getElementById("active-job-fare");
  const activeJobPickup = document.getElementById("active-job-pickup");
  const activeJobDropoff = document.getElementById("active-job-dropoff");
  const activeJobNotes = document.getElementById("active-job-notes");
  const activeJobNotesWrap = document.getElementById("active-job-notes-wrap");
  const activeJobBudget = document.getElementById("active-job-budget");
  const activeJobCustomer = document.getElementById("active-job-customer");
  const activeJobCallBtn = document.getElementById("active-job-call-btn");
  const navPickupBtn = document.getElementById("nav-pickup-btn");
  const navDropoffBtn = document.getElementById("nav-dropoff-btn");
  const jobInProgressBtn = document.getElementById("job-in-progress-btn");
  const jobCompleteBtn = document.getElementById("job-complete-btn");

  const jobsFeedList = document.getElementById("available-jobs-feed");
  const jobsCountPill = document.getElementById("jobs-count-pill");
  const refreshJobsBtn = document.getElementById("refresh-jobs-btn");

  let currentRider = null;
  let activeJob = null;
  let knownJobIds = new Set();
  let pollInterval = null;
  let gpsWatchId = null;
  let lastReminderChimeTime = 0;

  const STORAGE_KEY = "ccrc_rider_session";

  function getStoredRider() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    } catch (_) {
      return null;
    }
  }

  function setStoredRider(r) {
    if (r) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(r));
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
  }

  function syncRiderVoiceCall(job) {
    if (!window.CCRCVoiceCall || !currentRider) return;
    window.CCRCVoiceCall.configure({
      role: "rider",
      riderId: currentRider.id,
      riderPhone: currentRider.phone || "",
      bookingRef: job ? job.booking_code : null,
      bookingCode: job ? job.booking_code : "",
      peerName: job ? job.customer_name : "Passenger",
      peerPhone: job ? job.customer_phone : "",
      peerRoleLabel: "CCRC Passenger",
      canCall: Boolean(job && ["accepted", "in_progress"].includes(job.status)),
      onFallbackVoiceNote: () => {
        if (riderChatInput) riderChatInput.focus();
      }
    });
  }

  const forgotForm = document.getElementById("rider-forgot-form");
  const switchToForgotBtn = document.getElementById("switch-to-forgot-btn");
  const switchForgotToLoginBtn = document.getElementById("switch-forgot-to-login-btn");
  const forgotStatusMsg = document.getElementById("forgot-status-msg");

  if (switchToRegisterBtn) {
    switchToRegisterBtn.addEventListener("click", () => {
      loginForm.classList.add("hidden");
      if (forgotForm) forgotForm.classList.add("hidden");
      registerForm.classList.remove("hidden");
    });
  }
  if (switchToLoginBtn) {
    switchToLoginBtn.addEventListener("click", () => {
      registerForm.classList.add("hidden");
      if (forgotForm) forgotForm.classList.add("hidden");
      loginForm.classList.remove("hidden");
    });
  }
  if (switchToForgotBtn) {
    switchToForgotBtn.addEventListener("click", () => {
      loginForm.classList.add("hidden");
      registerForm.classList.add("hidden");
      if (forgotForm) {
        forgotForm.classList.remove("hidden");
        const loginPhoneVal = document.getElementById("login-phone")?.value.trim();
        const forgotPhoneInput = document.getElementById("forgot-phone");
        if (loginPhoneVal && forgotPhoneInput && !forgotPhoneInput.value) {
          forgotPhoneInput.value = loginPhoneVal;
        }
      }
    });
  }
  if (switchForgotToLoginBtn) {
    switchForgotToLoginBtn.addEventListener("click", () => {
      if (forgotForm) forgotForm.classList.add("hidden");
      registerForm.classList.add("hidden");
      loginForm.classList.remove("hidden");
    });
  }

  if (forgotForm) {
    forgotForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!forgotStatusMsg) return;
      forgotStatusMsg.classList.add("hidden");
      forgotStatusMsg.textContent = "";

      const phone = document.getElementById("forgot-phone")?.value.trim() || "";
      const identifier = document.getElementById("forgot-identifier")?.value.trim() || "";
      const newPwd = document.getElementById("forgot-new-pwd")?.value || "";
      const confirmPwd = document.getElementById("forgot-confirm-pwd")?.value || "";
      const resetBtn = document.getElementById("rider-reset-btn");

      if (newPwd !== confirmPwd) {
        forgotStatusMsg.style.background = "#fee2e2";
        forgotStatusMsg.style.color = "#991b1b";
        forgotStatusMsg.style.border = "1px solid #fca5a5";
        forgotStatusMsg.textContent = "New password and confirmation password do not match.";
        forgotStatusMsg.classList.remove("hidden");
        return;
      }

      resetBtn.disabled = true;
      resetBtn.textContent = "Verifying and saving...";

      try {
        const res = await fetch("/api/rider/forgot-password", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            phone: phone,
            identifier: identifier,
            new_password: newPwd,
          }),
        });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.error || "Failed to reset password.");
        }

        forgotStatusMsg.style.background = "#dcfce7";
        forgotStatusMsg.style.color = "#166534";
        forgotStatusMsg.style.border = "1px solid #86efac";
        forgotStatusMsg.innerHTML = "✅ <strong>Success!</strong> " + (data.message || "Your password has been reset.") + "<br><small>Returning to Log In...</small>";
        forgotStatusMsg.classList.remove("hidden");

        const loginPhoneInput = document.getElementById("login-phone");
        if (loginPhoneInput) loginPhoneInput.value = phone;

        setTimeout(() => {
          forgotForm.classList.add("hidden");
          loginForm.classList.remove("hidden");
          forgotStatusMsg.classList.add("hidden");
          const loginPwd = document.getElementById("login-password");
          if (loginPwd) loginPwd.focus();
        }, 1800);
      } catch (err) {
        forgotStatusMsg.style.background = "#fee2e2";
        forgotStatusMsg.style.color = "#991b1b";
        forgotStatusMsg.style.border = "1px solid #fca5a5";
        forgotStatusMsg.textContent = err.message;
        forgotStatusMsg.classList.remove("hidden");
      } finally {
        resetBtn.disabled = false;
        resetBtn.textContent = "Save New Password →";
      }
    });
  }

  if (loginForm) {
    loginForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      loginErrorMsg.classList.add("hidden");
      loginErrorMsg.textContent = "";

      const phone = document.getElementById("login-phone").value.trim();
      const password = document.getElementById("login-password").value.trim();
      const btn = document.getElementById("rider-login-btn");
      btn.disabled = true;
      btn.textContent = "Logging in...";

      try {
        const res = await fetch("/api/rider/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ phone, password }),
        });
        const data = await res.json();
        if (!res.ok) {
          if (res.status === 403 && data.pending) {
            loginErrorMsg.style.color = "#854d0e";
            loginErrorMsg.style.backgroundColor = "#fef9c3";
            loginErrorMsg.style.borderColor = "#facc15";
            loginErrorMsg.innerHTML = "⏳ <strong>ACCOUNT PENDING APPROVAL</strong><br>" + (data.error || "Please visit the CCRC Club Admin in person with your Driver's License, OR/CR, and motorcycle for inspection and account activation.");
            loginErrorMsg.classList.remove("hidden");
            return;
          }
          throw new Error(data.error || "Login failed");
        }

        setStoredRider(data.rider);
        initRiderSession(data.rider);
      } catch (err) {
        loginErrorMsg.style.color = "";
        loginErrorMsg.style.backgroundColor = "";
        loginErrorMsg.style.borderColor = "";
        loginErrorMsg.textContent = err.message;
        loginErrorMsg.classList.remove("hidden");
      } finally {
        btn.disabled = false;
        btn.textContent = "Log In as Rider →";
      }
    });
  }

  let currentAvatarBase64 = "";
  const regPhotoInput = document.getElementById("reg-photo");
  const photoPreviewImg = document.getElementById("photo-preview-img");
  const photoPlaceholderIcon = document.getElementById("photo-placeholder-icon");

  if (regPhotoInput) {
    regPhotoInput.addEventListener("change", function () {
      const file = this.files && this.files[0];
      if (!file) return;

      const reader = new FileReader();
      reader.onload = function (e) {
        const img = new Image();
        img.onload = function () {
          const maxDim = 500;
          let w = img.width;
          let h = img.height;
          if (w > maxDim || h > maxDim) {
            if (w > h) {
              h = Math.round((h * maxDim) / w);
              w = maxDim;
            } else {
              w = Math.round((w * maxDim) / h);
              h = maxDim;
            }
          }
          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext("2d");
          ctx.drawImage(img, 0, 0, w, h);
          currentAvatarBase64 = canvas.toDataURL("image/jpeg", 0.85);

          if (photoPreviewImg) {
            photoPreviewImg.src = currentAvatarBase64;
            photoPreviewImg.classList.remove("hidden");
          }
          if (photoPlaceholderIcon) {
            photoPlaceholderIcon.classList.add("hidden");
          }
        };
        img.src = e.target.result;
      };
      reader.readAsDataURL(file);
    });
  }

  if (registerForm) {
    registerForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      registerErrorMsg.classList.add("hidden");
      registerErrorMsg.textContent = "";

      const licenseVal = (document.getElementById("reg-license") ? document.getElementById("reg-license").value.trim().toUpperCase() : "");
      if (!licenseVal) {
        registerErrorMsg.textContent = "Please enter your Driver's License Number.";
        registerErrorMsg.classList.remove("hidden");
        return;
      }

      if (!currentAvatarBase64) {
        registerErrorMsg.textContent = "Please upload a clear profile picture (face photo).";
        registerErrorMsg.classList.remove("hidden");
        return;
      }

      const payload = {
        name: document.getElementById("reg-name").value.trim(),
        phone: document.getElementById("reg-phone").value.trim(),
        email: (document.getElementById("reg-email") ? document.getElementById("reg-email").value.trim().toLowerCase() : ""),
        license_no: licenseVal,
        bike_model: document.getElementById("reg-bike").value.trim(),
        plate_number: document.getElementById("reg-plate").value.trim(),
        municipality: document.getElementById("reg-mun").value,
        password: document.getElementById("reg-password").value,
        avatar_base64: currentAvatarBase64,
      };

      const btn = document.getElementById("rider-register-btn");
      btn.disabled = true;
      btn.textContent = "Registering...";

      try {
        const res = await fetch("/api/rider/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Registration failed");

        if (data.pending) {
          alert("✅ Your Rider Application was submitted successfully!\n\nStatus: PENDING APPROVAL\n\nPlease visit the CCRC Club Admin in person with your:\n1. Driver's License\n2. Motorcycle OR/CR\n3. Your motorcycle for physical inspection\n\nOnce approved by Admin, you can log in here.");
          registerForm.classList.add("hidden");
          loginForm.classList.remove("hidden");
          const loginPhoneInput = document.getElementById("login-phone");
          if (loginPhoneInput) {
            loginPhoneInput.value = payload.phone;
          }
          if (loginErrorMsg) {
            loginErrorMsg.style.color = "#854d0e";
            loginErrorMsg.style.backgroundColor = "#fef9c3";
            loginErrorMsg.style.borderColor = "#facc15";
            loginErrorMsg.innerHTML = "⏳ <strong>Application Submitted (PENDING APPROVAL)</strong><br>Please visit the CCRC Club Admin in person with your Driver's License, OR/CR, and motorcycle for inspection and activation.";
            loginErrorMsg.classList.remove("hidden");
          }
          return;
        }

        setStoredRider(data.rider);
        initRiderSession(data.rider);
      } catch (err) {
        registerErrorMsg.textContent = err.message;
        registerErrorMsg.classList.remove("hidden");
      } finally {
        btn.disabled = false;
        btn.textContent = "Register as CCRC Rider";
      }
    });
  }

  window.ccrcRiderLogout = handleRiderLogout;
  async function handleRiderLogout() {
    if (confirm("Are you sure you want to log out of your Rider Account?")) {
      setStoredRider(null);
      try {
        localStorage.removeItem("ccrc_rider");
        localStorage.removeItem(STORAGE_KEY);
      } catch (_) {}
      document.documentElement.classList.remove("is-rider-session");
      document.body.classList.remove("rider-logged-in");
      document.body.classList.remove("rh-has-active-trip");
      if (gpsWatchId) navigator.geolocation.clearWatch(gpsWatchId);
      if (pollInterval) clearInterval(pollInterval);
      releaseRiderWakeLock();

      document.querySelectorAll(".rider-logged-only, #bottom-nav-rider-logout, #header-rider-logout-btn").forEach((el) => {
        el.classList.add("hidden");
        el.style.setProperty("display", "none", "important");
      });
      document.querySelectorAll(".rider-unlogged-only, #bottom-nav-rider-back-home, #header-rider-back-home-btn").forEach((el) => {
        el.classList.remove("hidden");
        el.style.display = "";
      });

      try {
        await fetch("/api/rider/logout", { method: "POST" });
      } catch (_) {}
      window.location.href = "/rider";
    }
  }

  if (logoutBtn) {
    logoutBtn.addEventListener("click", handleRiderLogout);
  }
  const bottomNavLogout = document.getElementById("bottom-nav-rider-logout");
  if (bottomNavLogout) {
    bottomNavLogout.addEventListener("click", handleRiderLogout);
  }
  const headerNavLogout = document.getElementById("header-rider-logout-btn");
  if (headerNavLogout) {
    headerNavLogout.addEventListener("click", handleRiderLogout);
  }
  const bottomRiderRefresh = document.getElementById("bottom-rider-refresh-btn");
  if (bottomRiderRefresh) {
    bottomRiderRefresh.addEventListener("click", (e) => {
      if (e) e.preventDefault();
      if (typeof window.ccrcForceAppRefresh === "function") {
        window.ccrcForceAppRefresh();
      } else {
        window.location.reload();
      }
    });
  }

  function initRiderSession(rider) {
    currentRider = rider;
    document.documentElement.classList.add("is-rider-session");
    document.body.classList.add("rider-logged-in");

    document.querySelectorAll(".nav-book-item, #nav-book-link, #bottom-nav-book, #customer-signin-btn, #customer-logged-pill").forEach((el) => {
      el.style.setProperty("display", "none", "important");
      el.classList.add("hidden");
    });

    document.querySelectorAll(".rider-logged-only").forEach((el) => {
      el.classList.remove("hidden");
      el.style.display = "";
    });
    document.querySelectorAll(".rider-unlogged-only, #bottom-nav-rider-back-home, #header-rider-back-home-btn").forEach((el) => {
      el.classList.add("hidden");
      el.style.setProperty("display", "none", "important");
    });

    authSection.classList.add("hidden");
    dashSection.classList.remove("hidden");

    dashRiderName.textContent = rider.name;
    dashRiderBike.textContent = `${rider.bike_model} • Plate: ${rider.plate_number} • ${rider.municipality}`;

    const dashLicense = document.getElementById("dash-rider-license");
    if (dashLicense) {
      dashLicense.textContent = rider.license_no ? `License: ${rider.license_no}` : "";
    }
    const dashAvatar = document.getElementById("dash-rider-avatar-img");
    const dashAvatarFallback = document.getElementById("dash-rider-avatar-fallback");
    if (dashAvatar) {
      if (rider.avatar_url) {
        dashAvatar.src = rider.avatar_url;
        dashAvatar.classList.remove("hidden");
        if (dashAvatarFallback) dashAvatarFallback.classList.add("hidden");
      } else {
        dashAvatar.classList.add("hidden");
        if (dashAvatarFallback) {
          const initials = String(rider.name || "").trim().split(/\s+/).slice(0, 2).map((p) => p[0] || "").join("").toUpperCase();
          dashAvatarFallback.textContent = initials || "🛵";
          dashAvatarFallback.classList.remove("hidden");
        }
      }
    }

    onlineToggle.checked = rider.is_online === 1;
    updateOnlineBadge(rider.is_online === 1);
    if (rider.is_online === 1) {
      requestRiderWakeLock();
    }

    syncRiderVoiceCall(activeJob);

    startGpsBeacon();

    checkActiveJob();
    fetchAvailableJobs();
    fetchCoRiders();
    loadRiderTransactions();
    loadRiderReviews();

    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(() => {
      fetchCoRiders();
      loadRiderReviews();
      if (onlineToggle.checked) {
        fetchAvailableJobs();
        checkActiveJob();
      }
    }, 3500);
  }

  if (onlineToggle) {
    onlineToggle.addEventListener("change", async () => {
      const isOnline = onlineToggle.checked;
      updateOnlineBadge(isOnline);
      if (isOnline) {
        requestRiderWakeLock();
        const idleBanner = document.getElementById("rider-idle-timeout-banner");
        if (idleBanner) idleBanner.classList.add("hidden");
      } else {
        releaseRiderWakeLock();
      }
      if (isOnline && "Notification" in window && Notification.permission === "default") {
        try { Notification.requestPermission(); } catch(_) {}
      }
      try {
        await fetch("/api/rider/status", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rider_id: currentRider.id, is_online: isOnline }),
        });
        if (isOnline) {
          fetchAvailableJobs();
          checkActiveJob();
        } else {
          jobsFeedList.innerHTML = `<div class="empty-state">You are currently OFFLINE. Turn the switch above ON to receive booking requests in Camiguin.</div>`;
          jobsCountPill.textContent = "0";
        }
      } catch (_) {}
    });
  }

  function updateOnlineBadge(isOnline) {
    const heroBanner = document.getElementById("rider-status-banner");
    if (heroBanner) {
      heroBanner.classList.toggle("is-online", !!isOnline);
      heroBanner.classList.toggle("is-offline", !isOnline);
    }
    if (isOnline) {
      onlineStatusText.textContent = "🟢 ONLINE";
      onlineStatusText.style.color = "#047857";
    } else {
      onlineStatusText.textContent = "⚪ OFFLINE";
      onlineStatusText.style.color = "#64748b";
    }
  }

  const wakelockBar = document.getElementById("wakelock-bar");
  const wakelockIcon = document.getElementById("wakelock-icon");
  const wakelockStatusLabel = document.getElementById("wakelock-status-label");
  const wakelockToggleBtn = document.getElementById("wakelock-toggle-btn");

  let riderWakeLock = null;
  let isWakeLockEnabledByUser = true;

  async function requestRiderWakeLock() {
    if (!("wakeLock" in navigator)) {
      updateWakeLockUI(false, "unsupported");
      return;
    }
    if (!isWakeLockEnabledByUser) {
      updateWakeLockUI(false, "disabled_by_user");
      return;
    }
    const isOnline = onlineToggle ? onlineToggle.checked : false;
    if (!isOnline && !activeJob) {
      releaseRiderWakeLock();
      return;
    }
    try {
      if (!riderWakeLock) {
        riderWakeLock = await navigator.wakeLock.request("screen");
        riderWakeLock.addEventListener("release", () => {
          riderWakeLock = null;
          if (document.visibilityState === "visible" && (onlineToggle?.checked || activeJob) && isWakeLockEnabledByUser) {
            setTimeout(requestRiderWakeLock, 1000);
          }
        });
      }
      updateWakeLockUI(true, "active");
    } catch (err) {
      console.warn("Screen WakeLock failed to acquire:", err);
      updateWakeLockUI(false, "failed");
    }
  }

  async function releaseRiderWakeLock() {
    if (riderWakeLock) {
      try {
        await riderWakeLock.release();
      } catch (_) {}
      riderWakeLock = null;
    }
    updateWakeLockUI(false, "inactive");
  }

  function updateWakeLockUI(isActive, state) {
    if (!wakelockBar) return;
    wakelockBar.style.background = "";
    wakelockBar.style.borderColor = "";
    wakelockBar.style.color = "";
    wakelockBar.classList.remove("is-awake-on", "is-awake-off", "is-awake-unsupported");
    if (wakelockToggleBtn) {
      wakelockToggleBtn.style.background = "";
      wakelockToggleBtn.style.borderColor = "";
      wakelockToggleBtn.style.color = "";
    }

    if (state === "unsupported") {
      wakelockBar.classList.add("is-awake-unsupported");
      if (wakelockIcon) wakelockIcon.textContent = "ℹ️";
      if (wakelockStatusLabel) {
        wakelockStatusLabel.innerHTML = "<strong>Screen Timeout:</strong> Keep display awake via phone settings while riding.";
      }
      if (wakelockToggleBtn) wakelockToggleBtn.style.display = "none";
      return;
    }

    if (wakelockToggleBtn) wakelockToggleBtn.style.display = "";

    if (isActive) {
      wakelockBar.classList.add("is-awake-on");
      if (wakelockIcon) wakelockIcon.textContent = "🔆";
      if (wakelockStatusLabel) {
        wakelockStatusLabel.innerHTML = "<strong>Screen Awake:</strong> Active while on duty";
      }
      if (wakelockToggleBtn) {
        wakelockToggleBtn.textContent = "Awake: ON";
      }
    } else {
      wakelockBar.classList.add("is-awake-off");
      if (wakelockIcon) wakelockIcon.textContent = "💤";
      if (wakelockStatusLabel) {
        wakelockStatusLabel.innerHTML = "<strong>Screen Awake:</strong> Paused (standard lock)";
      }
      if (wakelockToggleBtn) {
        wakelockToggleBtn.textContent = "Awake: OFF";
      }
    }
  }

  if (wakelockToggleBtn) {
    wakelockToggleBtn.addEventListener("click", () => {
      isWakeLockEnabledByUser = !isWakeLockEnabledByUser;
      if (isWakeLockEnabledByUser) {
        requestRiderWakeLock();
      } else {
        releaseRiderWakeLock();
      }
    });
  }

  document.addEventListener("visibilitychange", async () => {
    if (document.visibilityState === "visible" && (onlineToggle?.checked || activeJob) && isWakeLockEnabledByUser) {
      await requestRiderWakeLock();
    }
  });

  function startGpsBeacon() {
    if (!navigator.geolocation || !currentRider) return;

    function sendLocation(lat, lng, speed, heading) {
      gpsStatusLabel.textContent = `Live GPS: ${lat.toFixed(4)}, ${lng.toFixed(4)} (Active)`;
      if (currentRider) {
        currentRider.last_lat = lat;
        currentRider.last_lng = lng;
      }
      updateRiderLiveMarkerOnJobMap(lat, lng, speed, heading);
      fetch("/api/rider/location", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          rider_id: currentRider.id,
          lat: lat,
          lng: lng,
          speed: speed || 0,
          heading: heading || 0,
          booking_id: activeJob ? activeJob.id : null,
        }),
      }).catch(() => {});
    }

    gpsWatchId = navigator.geolocation.watchPosition(
      (pos) => {
        sendLocation(
          pos.coords.latitude,
          pos.coords.longitude,
          pos.coords.speed,
          pos.coords.heading
        );
      },
      () => {
        gpsStatusLabel.textContent = "GPS Warning: Please enable Location on your phone.";
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 3000 }
    );
  }

  if (forceGpsBtn) {
    forceGpsBtn.addEventListener("click", () => {
      if (!navigator.geolocation) return;
      forceGpsBtn.textContent = "Syncing...";
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          forceGpsBtn.textContent = "Sync GPS";
          gpsStatusLabel.textContent = `GPS Synced: ${pos.coords.latitude.toFixed(4)}, ${pos.coords.longitude.toFixed(4)}`;
          if (currentRider) {
            currentRider.last_lat = pos.coords.latitude;
            currentRider.last_lng = pos.coords.longitude;
          }
          updateRiderLiveMarkerOnJobMap(pos.coords.latitude, pos.coords.longitude, pos.coords.speed, pos.coords.heading);
        },
        () => {
          forceGpsBtn.textContent = "Sync GPS";
          alert("Could not retrieve GPS coordinates. Please grant Location permission.");
        }
      );
    });
  }

  let riderJobMap = null;
  let riderJobPickupMarker = null;
  let riderJobDropoffMarker = null;
  let riderJobRiderMarker = null;
  let riderJobRouteLine = null;
  let riderJobStreetLayer = null;
  let riderJobSatGroup = null;
  let riderJobCurrentLayer = "street";
  let lastRiderGpsPos = null;
  let currentRiderBearing = 0;
  let currentJobIdOnMap = null;

  function calculateRiderBearing(lat1, lng1, lat2, lng2) {
    const dLng = ((lng2 - lng1) * Math.PI) / 180;
    const y = Math.sin(dLng) * Math.cos((lat2 * Math.PI) / 180);
    const x =
      Math.cos((lat1 * Math.PI) / 180) * Math.sin((lat2 * Math.PI) / 180) -
      Math.sin((lat1 * Math.PI) / 180) *
        Math.cos((lat2 * Math.PI) / 180) *
        Math.cos(dLng);
    let brng = (Math.atan2(y, x) * 180) / Math.PI;
    return (brng + 360) % 360;
  }

  function initRiderJobMap() {
    const mapEl = document.getElementById("rider-job-map");
    if (!mapEl || riderJobMap || typeof L === "undefined") return;

    const CAMIGUIN_BOUNDS = [
      [9.0500, 124.5800],
      [9.2900, 124.8300]
    ];

    riderJobMap = L.map(mapEl, {
      zoomControl: true,
      minZoom: 11,
      maxZoom: 19,
      maxBounds: CAMIGUIN_BOUNDS,
      maxBoundsViscosity: 1.0,
      bounceAtZoomLimits: true
    }).fitBounds(CAMIGUIN_BOUNDS);

    riderJobStreetLayer = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors',
    });

    const satImagery = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 19,
      attribution: 'Tiles &copy; Esri',
    });
    const satLabels = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 19,
      pane: "overlayPane",
    });
    riderJobSatGroup = L.layerGroup([satImagery, satLabels]);

    riderJobStreetLayer.addTo(riderJobMap);

    document.querySelectorAll("[data-rider-job-layer]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const layerType = btn.getAttribute("data-rider-job-layer");
        if (layerType === riderJobCurrentLayer) return;
        if (layerType === "satellite") {
          riderJobMap.removeLayer(riderJobStreetLayer);
          riderJobSatGroup.addTo(riderJobMap);
          riderJobCurrentLayer = "satellite";
        } else {
          riderJobMap.removeLayer(riderJobSatGroup);
          riderJobStreetLayer.addTo(riderJobMap);
          riderJobCurrentLayer = "street";
        }
        document.querySelectorAll("[data-rider-job-layer]").forEach((b) => {
          const isActive = b.getAttribute("data-rider-job-layer") === layerType;
          b.classList.toggle("active", isActive);
          if (isActive) {
            b.style.background = "#f97316";
            b.style.color = "#fff";
          } else {
            b.style.background = "transparent";
            b.style.color = "#475569";
          }
        });
      });
    });

    // Updated Camiguin local landmark labels (overrides stale OSM tile text like old Bagsakan -> MR. DIY)
    const riderUpdatedPoiLayer = L.layerGroup([
      L.marker([9.25389, 124.71620], {
        icon: L.divIcon({
          className: "ccrc-updated-poi-icon",
          html: `<div class="ccrc-updated-poi-badge" title="Mr. DIY Camiguin (Formerly Bagsakan), Mambajao">🛠️ MR. DIY</div>`,
          iconSize: [0, 0],
        }),
        interactive: false,
        zIndexOffset: -100,
      }),
    ]);
    const syncRiderPoiLayer = () => {
      if (riderJobMap.getZoom() >= 16) {
        if (!riderJobMap.hasLayer(riderUpdatedPoiLayer)) riderUpdatedPoiLayer.addTo(riderJobMap);
      } else if (riderJobMap.hasLayer(riderUpdatedPoiLayer)) {
        riderJobMap.removeLayer(riderUpdatedPoiLayer);
      }
    };
    riderJobMap.on("zoomend", syncRiderPoiLayer);
    syncRiderPoiLayer();

    const recenterBtn = document.getElementById("rider-job-recenter-btn");
    if (recenterBtn) {
      recenterBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (!riderJobMap) return;
        if (lastRiderGpsPos) {
          riderJobMap.flyTo([lastRiderGpsPos.lat, lastRiderGpsPos.lng], 16, { duration: 0.8 });
        } else if (currentRider && currentRider.last_lat && currentRider.last_lng) {
          riderJobMap.flyTo([currentRider.last_lat, currentRider.last_lng], 16, { duration: 0.8 });
        } else if (riderJobRouteLine) {
          riderJobMap.fitBounds(riderJobRouteLine.getBounds(), { padding: [40, 40] });
        }
      });
    }

    const fitRouteBtn = document.getElementById("rider-job-fit-route-btn");
    if (fitRouteBtn) {
      fitRouteBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (!riderJobMap) return;
        if (riderJobRouteLine) {
          riderJobMap.fitBounds(riderJobRouteLine.getBounds(), { padding: [40, 40] });
        } else if (activeJob && activeJob.pickup_lat && activeJob.dropoff_lat) {
          const bounds = L.latLngBounds(
            [activeJob.pickup_lat, activeJob.pickup_lng],
            [activeJob.dropoff_lat, activeJob.dropoff_lng]
          );
          riderJobMap.fitBounds(bounds, { padding: [40, 40] });
        }
      });
    }

    const fsBtn = document.getElementById("rider-job-fullscreen-btn");
    const container = document.getElementById("rider-job-map-container");
    if (fsBtn && container) {
      fsBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const isFs = container.classList.toggle("is-fullscreen");
        fsBtn.innerHTML = isFs ? "<span>✕</span>" : "<span>⛶</span>";
        setTimeout(() => {
          if (riderJobMap) riderJobMap.invalidateSize();
        }, 200);
      });
    }
  }

  function updateRiderLiveMarkerOnJobMap(lat, lng, speed = 0, serverHeading = 0) {
    if (!lat || !lng) return;
    if (!riderJobMap) return;

    if (serverHeading && serverHeading > 0) {
      currentRiderBearing = Math.round(serverHeading);
    } else if (lastRiderGpsPos) {
      const distDelta = Math.hypot(lat - lastRiderGpsPos.lat, lng - lastRiderGpsPos.lng);
      if (distDelta > 0.00006) {
        currentRiderBearing = Math.round(calculateRiderBearing(lastRiderGpsPos.lat, lastRiderGpsPos.lng, lat, lng));
      }
    }
    lastRiderGpsPos = { lat, lng, speed, heading: currentRiderBearing };

    const speedDisplay = (speed && speed > 2) ? `${Math.round(speed)} km/h` : '';

    const bikeIcon = L.divIcon({
      className: "ccrc-rider-3d-marker",
      html: `
        <div class="rider-3d-wrap">
          <div class="rider-radar-pulse"></div>
          <div class="rider-heading-cone" style="transform: rotate(${currentRiderBearing}deg);"></div>
          <div class="rider-3d-avatar" title="${escapeHtml(currentRider?.name || 'You (Rider)')}">
            <span>🏍️</span>
          </div>
          ${speedDisplay ? `<span class="rider-speed-badge">${speedDisplay}</span>` : ''}
        </div>
      `,
      iconSize: [48, 48],
      iconAnchor: [24, 24],
    });

    if (!riderJobRiderMarker) {
      riderJobRiderMarker = L.marker([lat, lng], { icon: bikeIcon, zIndexOffset: 1000 })
        .addTo(riderJobMap)
        .bindPopup(`<strong>🛵 ${escapeHtml(currentRider?.name || 'You (Rider)')}</strong><br>Your live GPS location`);
    } else {
      riderJobRiderMarker.setIcon(bikeIcon);
      riderJobRiderMarker.setLatLng([lat, lng]);
    }
  }

  function renderJobOnRiderMap(job) {
    if (!job) {
      if (riderJobPickupMarker && riderJobMap) { riderJobMap.removeLayer(riderJobPickupMarker); riderJobPickupMarker = null; }
      if (riderJobDropoffMarker && riderJobMap) { riderJobMap.removeLayer(riderJobDropoffMarker); riderJobDropoffMarker = null; }
      if (riderJobRouteLine && riderJobMap) { riderJobMap.removeLayer(riderJobRouteLine); riderJobRouteLine = null; }
      currentJobIdOnMap = null;
      return;
    }

    initRiderJobMap();
    if (!riderJobMap) return;

    setTimeout(() => {
      if (riderJobMap) riderJobMap.invalidateSize();
    }, 150);

    const hasNewJob = currentJobIdOnMap !== job.id;
    currentJobIdOnMap = job.id;

    if ((!job.pickup_lat || !job.dropoff_lat) && (job.pickup_address || job.dropoff_address)) {
      fetch("/api/fare-estimate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          pickup_address: job.pickup_address,
          dropoff_address: job.dropoff_address,
          service_type: job.service_type || "pahatud",
        }),
      })
        .then((r) => r.json())
        .then((data) => {
          if (data && data.resolved_pickup && data.resolved_dropoff) {
            job.pickup_lat = data.resolved_pickup.lat;
            job.pickup_lng = data.resolved_pickup.lng;
            job.dropoff_lat = data.resolved_dropoff.lat;
            job.dropoff_lng = data.resolved_dropoff.lng;
            renderJobOnRiderMap(job);
          }
        })
        .catch(() => {});
    }

    if (job.pickup_lat && job.pickup_lng) {
      const greenIcon = L.divIcon({
        className: "custom-pin",
        html: `<div style="background:#16a34a;color:#fff;width:34px;height:34px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:16px;box-shadow:0 3px 10px rgba(0,0,0,0.35);border:2.5px solid #fff;">🟢</div>`,
        iconSize: [34, 34],
        iconAnchor: [17, 17],
      });
      if (!riderJobPickupMarker) {
        riderJobPickupMarker = L.marker([job.pickup_lat, job.pickup_lng], { icon: greenIcon })
          .addTo(riderJobMap)
          .bindPopup(`<strong>🟢 Pickup / Store:</strong><br>${escapeHtml(job.pickup_address)}`);
      } else {
        riderJobPickupMarker.setLatLng([job.pickup_lat, job.pickup_lng]);
        riderJobPickupMarker.setPopupContent(`<strong>🟢 Pickup / Store:</strong><br>${escapeHtml(job.pickup_address)}`);
      }
    }

    if (job.dropoff_lat && job.dropoff_lng) {
      const redIcon = L.divIcon({
        className: "custom-pin",
        html: `<div style="background:#dc2626;color:#fff;width:34px;height:34px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:16px;box-shadow:0 3px 10px rgba(0,0,0,0.35);border:2.5px solid #fff;">🏁</div>`,
        iconSize: [34, 34],
        iconAnchor: [17, 17],
      });
      if (!riderJobDropoffMarker) {
        riderJobDropoffMarker = L.marker([job.dropoff_lat, job.dropoff_lng], { icon: redIcon })
          .addTo(riderJobMap)
          .bindPopup(`<strong>🏁 Dropoff / Destination:</strong><br>${escapeHtml(job.dropoff_address)}`);
      } else {
        riderJobDropoffMarker.setLatLng([job.dropoff_lat, job.dropoff_lng]);
        riderJobDropoffMarker.setPopupContent(`<strong>🏁 Dropoff / Destination:</strong><br>${escapeHtml(job.dropoff_address)}`);
      }
    }

    if (job.pickup_lat && job.dropoff_lat && (hasNewJob || !riderJobRouteLine)) {
      const pLat = job.pickup_lat;
      const pLng = job.pickup_lng;
      const dLat = job.dropoff_lat;
      const dLng = job.dropoff_lng;

      if (riderJobRouteLine) riderJobMap.removeLayer(riderJobRouteLine);
      riderJobRouteLine = L.polyline(
        [
          [pLat, pLng],
          [dLat, dLng],
        ],
        { color: "#64748b", weight: 4, opacity: 0.55, dashArray: "7, 8" }
      ).addTo(riderJobMap);
      riderJobMap.fitBounds(riderJobRouteLine.getBounds(), { padding: [40, 40] });

      const applyRiderRoute = (rawCoords, distKm) => {
        if (Array.isArray(rawCoords) && rawCoords.length >= 2) {
          const roadCoords = rawCoords.map((pt) => {
            const n1 = parseFloat(pt[0]);
            const n2 = parseFloat(pt[1]);
            if (n1 > 50 && n2 < 50) return [n2, n1];
            return [n1, n2];
          });
          if (riderJobRouteLine) riderJobMap.removeLayer(riderJobRouteLine);
          riderJobRouteLine = L.polyline(roadCoords, {
            color: "#ef4444",
            weight: 5,
            opacity: 1.0,
            lineCap: "round",
            lineJoin: "round",
          }).addTo(riderJobMap);
          riderJobMap.fitBounds(riderJobRouteLine.getBounds(), { padding: [40, 40] });
        }
        if (typeof distKm === "number" && !isNaN(distKm)) {
          const distInfo = document.getElementById("rider-job-distance-info");
          if (distInfo) {
            const km = Number(distKm).toFixed(1);
            const mins = Math.max(2, Math.round((distKm / 30) * 60));
            distInfo.textContent = `📍 ${km} km (~${mins} mins trip)`;
          }
        }
      };

      fetch(`/api/road-route?p_lat=${pLat}&p_lng=${pLng}&d_lat=${dLat}&d_lng=${dLng}`)
        .then((r) => r.json())
        .then(async (data) => {
          let bestCoords = data && Array.isArray(data.route_coords) ? data.route_coords : null;
          let bestKm = data && typeof data.road_km === "number" ? data.road_km : (data && typeof data.distance_km === "number" ? data.distance_km : null);
          if (!data || !data.is_exact_road) {
            const mirrors = [
              `https://routing.openstreetmap.de/routed-car/route/v1/driving/${pLng},${pLat};${dLng},${dLat}?overview=full&geometries=geojson`,
              `https://router.project-osrm.org/route/v1/driving/${pLng},${pLat};${dLng},${dLat}?overview=full&geometries=geojson`,
            ];
            for (const url of mirrors) {
              try {
                const mr = await fetch(url);
                if (!mr.ok) continue;
                const md = await mr.json();
                if (md && md.code === "Ok" && md.routes && md.routes[0] && md.routes[0].geometry) {
                  const pts = md.routes[0].geometry.coordinates.map((c) => [c[1], c[0]]);
                  if (pts.length >= 2) {
                    bestCoords = pts;
                    bestKm = parseFloat((Number(md.routes[0].distance || 0) / 1000).toFixed(2));
                    break;
                  }
                }
              } catch (_) {}
            }
          }
          applyRiderRoute(bestCoords, bestKm);
        })
        .catch(() => {});
    }

    if (lastRiderGpsPos) {
      updateRiderLiveMarkerOnJobMap(lastRiderGpsPos.lat, lastRiderGpsPos.lng, lastRiderGpsPos.speed, lastRiderGpsPos.heading);
    } else if (currentRider && currentRider.last_lat && currentRider.last_lng) {
      updateRiderLiveMarkerOnJobMap(currentRider.last_lat, currentRider.last_lng, 0, 0);
    }

    if (navigator.geolocation) {
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          if (currentRider) {
            currentRider.last_lat = pos.coords.latitude;
            currentRider.last_lng = pos.coords.longitude;
          }
          updateRiderLiveMarkerOnJobMap(pos.coords.latitude, pos.coords.longitude, pos.coords.speed, pos.coords.heading);
        },
        () => {},
        { enableHighAccuracy: true, timeout: 5000, maximumAge: 5000 }
      );
    }
  }

  function renderActiveJobCard(job) {
    syncRiderVoiceCall(job);

    if (!job) {
      if (activeJobBox) activeJobBox.classList.add("hidden");
      document.body.classList.remove("rh-has-active-trip");
      resetRiderChat(null);
      renderJobOnRiderMap(null);
      return;
    }
    resetRiderChat(job);

    if (activeJobBox) activeJobBox.classList.remove("hidden");
    document.body.classList.add("rh-has-active-trip");
    if (activeJobCode) activeJobCode.textContent = job.booking_code;
    const activeSvcRaw = String(job.service_type || "").toLowerCase();
    const isTourActive = ["tour_guide", "tour"].includes(activeSvcRaw);
    const isSurpriseActive = ["surprise", "surprise_delivery"].includes(activeSvcRaw);
    const isExtraPaxActive = String(job.item_notes || "").toLowerCase().includes("passenger +1");
    if (activeJobTitle) {
      const prefix = isTourActive
        ? "🏝️ 1-DAY TOUR GUIDE"
        : (isSurpriseActive ? "🎁 SURPRISE DELIVERY" : (isExtraPaxActive ? "👥 PASSENGER +1 (×2)" : job.service_type.toUpperCase()));
      activeJobTitle.textContent = `${prefix} • ${job.dropoff_address}`;
    }
    updateRiderFareLabel(job);
    if (activeJobPickup) activeJobPickup.textContent = job.pickup_address;
    if (activeJobDropoff) activeJobDropoff.textContent = job.dropoff_address;
    if (activeJobCustomer) activeJobCustomer.textContent = `${job.customer_name} (${job.customer_phone})`;
    {
      const custImg = document.getElementById("active-job-customer-avatar");
      const custIcon = document.getElementById("active-job-customer-icon");
      const custPhoto = typeof job.customer_avatar === "string" && job.customer_avatar.startsWith("/media/") ? job.customer_avatar : "";
      if (custImg) {
        if (custPhoto) {
          custImg.src = custPhoto;
          custImg.classList.remove("hidden");
          if (custIcon) custIcon.classList.add("hidden");
        } else {
          custImg.removeAttribute("src");
          custImg.classList.add("hidden");
          if (custIcon) custIcon.classList.remove("hidden");
        }
      }
    }
    const custBadgeEl = document.getElementById("active-job-customer-badge");
    if (custBadgeEl) {
      if (job.customer_verified) {
        custBadgeEl.innerHTML = `<span class="badge" style="background:#dcfce7;color:#15803d;font-size:0.75rem;font-weight:700;padding:2px 8px;border-radius:10px;border:1px solid #86efac;display:inline-flex;align-items:center;gap:4px;">🛡️ Verified Passenger ✓ ${job.customer_total_rides > 0 ? `(${job.customer_total_rides} completed trips)` : ''}</span>`;
      } else if (job.customer_total_rides > 0) {
        custBadgeEl.innerHTML = `<span class="badge" style="background:#e0f2fe;color:#0369a1;font-size:0.75rem;padding:2px 8px;border-radius:10px;">👍 Repeat Passenger (${job.customer_total_rides} rides)</span>`;
      } else {
        custBadgeEl.innerHTML = `<span class="badge" style="background:#fef3c7;color:#b45309;font-size:0.75rem;padding:2px 8px;border-radius:10px;">👤 First-Time Passenger</span>`;
      }
    }
    if (activeJobCallBtn) {
      activeJobCallBtn.href = `tel:${job.customer_phone}`;
      if (!activeJobCallBtn.dataset.voiceBound) {
        activeJobCallBtn.dataset.voiceBound = "1";
        activeJobCallBtn.addEventListener("click", (e) => {
          if (window.CCRCVoiceCall && activeJob) {
            e.preventDefault();
            window.CCRCVoiceCall.startCall();
          }
        });
      }
    }

    const badgeEl = document.getElementById("active-job-status-badge");
    if (badgeEl) {
      if (job.status === "in_progress") {
        badgeEl.textContent = "🚀 Heading to Destination (In Transit)";
        badgeEl.className = "badge badge-primary";
      } else if (job.status === "accepted") {
        badgeEl.textContent = job.scheduled_at
          ? `🛵 Accepted • Heading (${job.scheduled_at.replace('T', ' ')})`
          : "🛵 Accepted • Heading to Destination";
        badgeEl.className = "badge badge-success";
      } else if (job.scheduled_at) {
        badgeEl.textContent = `📅 Advance Trip (${job.scheduled_at.replace('T', ' ')})`;
        badgeEl.className = "badge badge-primary";
      } else {
        badgeEl.textContent = "Ongoing Active Trip";
        badgeEl.className = "badge badge-success";
      }
    }

    if (navPickupBtn) {
      if (job.pickup_lat && job.pickup_lng) {
        navPickupBtn.href = `https://www.google.com/maps/dir/?api=1&destination=${job.pickup_lat},${job.pickup_lng}`;
        navPickupBtn.classList.remove("hidden");
      } else {
        navPickupBtn.href = `https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(job.pickup_address)}`;
      }
    }

    if (navDropoffBtn) {
      if (job.dropoff_lat && job.dropoff_lng) {
        navDropoffBtn.href = `https://www.google.com/maps/dir/?api=1&destination=${job.dropoff_lat},${job.dropoff_lng}`;
        navDropoffBtn.classList.remove("hidden");
      } else {
        navDropoffBtn.href = `https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(job.dropoff_address)}`;
      }
    }

    if (activeJobNotesWrap && activeJobNotes) {
      if (job.item_notes) {
        if (isSurpriseActive) {
          const parts = String(job.item_notes).split(" | ").map((s) => s.trim()).filter(Boolean);
          activeJobNotes.innerHTML = parts
            .map((p, idx) => `<div style="${idx === 0 ? 'font-weight:800;color:#be123c;margin-bottom:3px;' : 'margin-top:2px;color:#334155;'}">${escapeHtml(p)}</div>`)
            .join("");
          activeJobNotesWrap.style.background = "#fff1f2";
          activeJobNotesWrap.style.borderColor = "#fda4af";
        } else {
          activeJobNotes.textContent = job.item_notes;
          activeJobNotesWrap.style.background = "";
          activeJobNotesWrap.style.borderColor = "";
        }
        if (activeJobBudget) {
          if (job.estimated_budget && job.estimated_budget > 0) {
            activeJobBudget.textContent = isSurpriseActive
              ? `🎁 Gift / Cake & Flowers Budget to Advance: ₱${job.estimated_budget}`
              : `Shopping Budget to Advance: ₱${job.estimated_budget}`;
          } else {
            activeJobBudget.textContent = "";
          }
        }
        activeJobNotesWrap.classList.remove("hidden");
      } else {
        activeJobNotesWrap.classList.add("hidden");
      }
    }

    const acceptedStepRow = document.getElementById("rh-step-accepted-row");
    const jobArrivedBtn = document.getElementById("job-arrived-btn");
    if (badgeEl && job.status === "accepted" && job.arrived_at) {
      badgeEl.textContent = "📍 Arrived at Pickup • Waiting for Passenger";
      badgeEl.className = "badge badge-success";
    }
    if (jobArrivedBtn) {
      const isArrived = Boolean(job.arrived_at);
      jobArrivedBtn.classList.toggle("is-arrived", isArrived);
      jobArrivedBtn.disabled = isArrived;
      jobArrivedBtn.textContent = isArrived ? "✓ Arrived" : "📍 Arrived";
      if (!jobArrivedBtn.dataset.boundArrived) {
        jobArrivedBtn.dataset.boundArrived = "1";
        jobArrivedBtn.addEventListener("click", async () => {
          if (!activeJob || activeJob.arrived_at) return;
          jobArrivedBtn.disabled = true;
          jobArrivedBtn.textContent = "Notifying...";
          try {
            const res = await fetch(`/api/bookings/${activeJob.id}/arrived`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({}),
            });
            const data = await res.json().catch(() => null);
            if (res.ok && data && data.job) {
              activeJob = data.job;
              if (window.playDispatchChime) {
                try { window.playDispatchChime(); } catch (_) {}
              }
              renderActiveJobCard(activeJob);
              return;
            }
          } catch (_) {}
          jobArrivedBtn.disabled = false;
          jobArrivedBtn.textContent = "📍 Arrived";
        });
      }
    }

    if (jobInProgressBtn && jobCompleteBtn) {
      if (job.status === "accepted") {
        if (acceptedStepRow) acceptedStepRow.classList.remove("hidden");
        jobInProgressBtn.classList.remove("hidden");
        jobCompleteBtn.classList.add("hidden");
      } else if (job.status === "in_progress") {
        if (acceptedStepRow) acceptedStepRow.classList.add("hidden");
        jobInProgressBtn.classList.add("hidden");
        jobCompleteBtn.classList.remove("hidden");
      }
    }

    renderRiderDiscountSection(job);
    renderRiderReceiptSection(job);
    renderJobOnRiderMap(job);
  }

  function updateRiderFareLabel(job) {
    if (!activeJobFare || !job) return;
    const fare = Number(job.fare_amount) || 0;
    const disc = Number(job.discount_amount) || 0;
    const orig = Math.round(fare + disc);
    const bought = Number(job.purchase_amount) || 0;
    const discTag = disc > 0 ? ` (was ₱${orig.toLocaleString("en-PH")} · -₱${Math.round(disc)} off)` : "";
    activeJobFare.textContent = bought > 0
      ? `Total to Collect: ₱${Math.round(fare + bought).toLocaleString("en-PH")} (Fare ₱${Math.round(fare)}${discTag} + Items ₱${bought.toFixed(2)})`
      : `Fare to Collect: ₱${Math.round(fare).toLocaleString("en-PH")}${discTag}`;
  }

  function renderRiderDiscountSection(job) {
    const box = document.getElementById("rider-discount-box");
    const pillsWrap = document.getElementById("rider-discount-quick-pills");
    const statusPill = document.getElementById("rider-discount-status-pill");
    const finalInput = document.getElementById("rider-final-fare-input");
    const resetBtn = document.getElementById("rider-reset-discount-btn");
    const noteEl = document.getElementById("rider-discount-note");
    if (!box) return;
    if (!job || job.status === "completed" || job.status === "cancelled") {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");

    const curFare = Number(job.fare_amount) || 0;
    const curDisc = Number(job.discount_amount) || 0;
    const origFare = Math.round(curFare + curDisc);

    if (finalInput) {
      finalInput.max = String(origFare);
      finalInput.placeholder = origFare > 5
        ? `Agreed fare (e.g. ${Math.floor((origFare - 1) / 5) * 5})`
        : "Agreed fare (₱)";
      if (document.activeElement !== finalInput) {
        finalInput.value = curDisc > 0 ? String(Math.round(curFare)) : "";
      }
    }

    if (statusPill) {
      if (curDisc > 0) {
        statusPill.textContent = `-₱${Math.round(curDisc)} Applied ✓`;
        statusPill.style.background = "#dcfce7";
        statusPill.style.color = "#15803d";
      } else {
        statusPill.textContent = "Optional";
        statusPill.style.background = "#e2e8f0";
        statusPill.style.color = "#475569";
      }
    }

    if (resetBtn) {
      resetBtn.classList.toggle("hidden", !(curDisc > 0));
    }

    if (noteEl) {
      noteEl.textContent = curDisc > 0
        ? `Original ₱${origFare.toLocaleString("en-PH")} − ₱${Math.round(curDisc)} discount = Final Fare ₱${Math.round(curFare).toLocaleString("en-PH")} (visible to passenger).`
        : `Original Fare: ₱${origFare.toLocaleString("en-PH")} • Tap a quick option or type the agreed fare if passenger asks for a discount.`;
    }

    if (pillsWrap) {
      const options = [];
      const seenTargets = new Set();
      const addOpt = (target, label) => {
        const t = Math.round(target);
        if (t < 0 || t >= origFare || seenTargets.has(t)) return;
        seenTargets.add(t);
        options.push({ target: t, disc: origFare - t, label });
      };

      // Smart round-down to nearest ₱5 and ₱10 (e.g., ₱83 -> Round to ₱80 (-₱3)!)
      const floor5 = Math.floor(origFare / 5) * 5;
      if (floor5 > 0 && floor5 < origFare) {
        addOpt(floor5, `Round to ₱${floor5} (-₱${origFare - floor5})`);
      }
      const floor10 = Math.floor(origFare / 10) * 10;
      if (floor10 > 0 && floor10 < origFare) {
        addOpt(floor10, `Round to ₱${floor10} (-₱${origFare - floor10})`);
      }
      if (origFare - 5 >= 10) addOpt(origFare - 5, `-₱5 (₱${origFare - 5})`);
      if (origFare - 10 >= 10) addOpt(origFare - 10, `-₱10 (₱${origFare - 10})`);
      if (origFare - 20 >= 20 && options.length < 3) addOpt(origFare - 20, `-₱20 (₱${origFare - 20})`);

      pillsWrap.innerHTML = options.slice(0, 3).map((opt) => {
        const isActive = curDisc > 0 && Math.abs(curFare - opt.target) < 0.01;
        return `<button type="button" class="rider-discount-pill${isActive ? " active" : ""}" data-final-fare="${opt.target}">${escapeHtml(opt.label)}</button>`;
      }).join("");
    }
  }

  async function applyRiderFareDiscount(targetFinalFare) {
    if (!activeJob) {
      alert("No active trip found.");
      return;
    }
    const curFare = Number(activeJob.fare_amount) || 0;
    const curDisc = Number(activeJob.discount_amount) || 0;
    const origFare = Math.round(curFare + curDisc);
    const cleanFinal = Number(targetFinalFare);
    if (!Number.isFinite(cleanFinal) || cleanFinal < 0) {
      alert("Please enter a valid agreed fare amount (for example: 80).");
      return;
    }
    if (cleanFinal > origFare) {
      alert(`Agreed fare (₱${cleanFinal}) cannot be higher than the original fare (₱${origFare}).`);
      return;
    }
    const applyBtn = document.getElementById("rider-apply-discount-btn");
    const resetBtn = document.getElementById("rider-reset-discount-btn");
    if (applyBtn) applyBtn.disabled = true;
    if (resetBtn) resetBtn.disabled = true;
    try {
      const res = await fetch(`/api/bookings/${activeJob.id}/discount`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ final_fare: cleanFinal }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Could not apply discount.");
      activeJob.fare_amount = data.fare_amount;
      activeJob.discount_amount = data.discount_amount;
      updateRiderFareLabel(activeJob);
      renderRiderDiscountSection(activeJob);
      renderRiderReceiptSection(activeJob);
      pollRiderChat();
    } catch (err) {
      alert(err.message || "Could not apply fare discount.");
    } finally {
      if (applyBtn) applyBtn.disabled = false;
      if (resetBtn) resetBtn.disabled = false;
    }
  }

  const riderDiscountQuickPills = document.getElementById("rider-discount-quick-pills");
  if (riderDiscountQuickPills) {
    riderDiscountQuickPills.addEventListener("click", (e) => {
      const btn = e.target.closest(".rider-discount-pill");
      if (!btn) return;
      const targetVal = parseFloat(btn.getAttribute("data-final-fare"));
      if (Number.isFinite(targetVal)) {
        applyRiderFareDiscount(targetVal);
      }
    });
  }

  const riderApplyDiscountBtn = document.getElementById("rider-apply-discount-btn");
  const riderFinalFareInput = document.getElementById("rider-final-fare-input");
  const riderResetDiscountBtn = document.getElementById("rider-reset-discount-btn");
  if (riderApplyDiscountBtn && riderFinalFareInput) {
    riderApplyDiscountBtn.addEventListener("click", () => {
      const val = parseFloat(riderFinalFareInput.value);
      applyRiderFareDiscount(val);
    });
    riderFinalFareInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        const val = parseFloat(riderFinalFareInput.value);
        applyRiderFareDiscount(val);
      }
    });
  }
  if (riderResetDiscountBtn) {
    riderResetDiscountBtn.addEventListener("click", () => {
      if (!activeJob) return;
      const origFare = Math.round((Number(activeJob.fare_amount) || 0) + (Number(activeJob.discount_amount) || 0));
      applyRiderFareDiscount(origFare);
    });
  }

  function isHandoverProofService(svcRaw) {
    const svc = String(svcRaw || "").toLowerCase();
    return !(svc === "pahatud" || svc === "pakuha" || svc === "tour_guide" || svc === "tour");
  }

  function renderRiderHandoverSection(job) {
    const sec = document.getElementById("active-job-handover-section");
    const previewWrap = document.getElementById("rider-handover-preview-wrap");
    const imgPreview = document.getElementById("rider-handover-img-preview");
    const linkPreview = document.getElementById("rider-handover-preview-link");
    const badge = document.getElementById("rider-handover-status-badge");
    const desc = document.getElementById("rider-handover-desc");
    const btnText = document.getElementById("rider-handover-btn-text");
    const recInput = document.getElementById("rider-handover-recipient");

    if (!sec) return;
    if (!job || !isHandoverProofService(job.service_type)) {
      sec.classList.add("hidden");
      sec.style.display = "none";
      return;
    }
    sec.style.display = "";
    sec.classList.remove("hidden");

    const svc = String(job.service_type || "").toLowerCase();
    const isSurprise = (svc === "surprise" || svc === "surprise_delivery");
    sec.classList.toggle("is-surprise", isSurprise);
    if (desc) {
      desc.textContent = isSurprise
        ? "🎁 Surprise Delivery: Snap a photo of the recipient with the cake/flowers/gift for instant verified proof!"
        : "📦 Errand & Courier: Snap a photo when handing over the parcel or item to the recipient.";
    }
    if (recInput && document.activeElement !== recInput && job.handover_recipient_name) {
      recInput.value = job.handover_recipient_name;
    }
    if (job.handover_photo_url) {
      if (previewWrap) previewWrap.classList.remove("hidden");
      if (imgPreview) imgPreview.src = job.handover_photo_url;
      if (linkPreview) linkPreview.href = job.handover_photo_url;
      if (badge) {
        badge.textContent = "✓ Handover Verified";
        badge.style.background = "#ccfbf1";
        badge.style.color = "#0f766e";
      }
      if (btnText) btnText.textContent = "Replace Handover Photo";
    } else {
      if (previewWrap) previewWrap.classList.add("hidden");
      if (imgPreview) imgPreview.src = "";
      if (linkPreview) linkPreview.href = "#";
      if (badge) {
        badge.textContent = isSurprise ? "🎁 Recommended" : "📦 Recommended";
        badge.style.background = isSurprise ? "#ffe4e6" : "#e0f2fe";
        badge.style.color = isSurprise ? "#be123c" : "#0369a1";
      }
      if (btnText) btnText.textContent = "Snap / Upload Handover Photo";
    }
  }

  async function uploadRiderHandoverPhoto(file, recipientName) {
    if (!file || !activeJob) return null;
    const dataUrl = await resizeImageToDataUrl(file, 1200, 1200, 0.82);
    const res = await fetch(`/api/bookings/${activeJob.id}/handover-photo`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        handover_image: dataUrl,
        recipient_name: (recipientName || "").trim(),
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || "Failed to upload handover photo.");
    activeJob.handover_photo_url = data.handover_photo_url;
    activeJob.handover_recipient_name = data.handover_recipient_name || "";
    activeJob.handover_photo_at = data.handover_photo_at || "";
    renderRiderHandoverSection(activeJob);
    try { pollRiderChat(); } catch (_) {}
    if ("vibrate" in navigator) {
      try { navigator.vibrate([120, 70, 160]); } catch (_) {}
    }
    return data;
  }

  const handoverFileInput = document.getElementById("rider-handover-file-input");
  const handoverSpinner = document.getElementById("rider-handover-uploading-spinner");
  if (handoverFileInput) {
    handoverFileInput.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file || !activeJob) return;
      if (handoverSpinner) handoverSpinner.classList.remove("hidden");
      try {
        const recName = document.getElementById("rider-handover-recipient")?.value || "";
        await uploadRiderHandoverPhoto(file, recName);
        alert("✅ Proof of Handover photo saved and sent to the customer!");
      } catch (err) {
        alert("Error saving handover photo: " + err.message);
      } finally {
        if (handoverSpinner) handoverSpinner.classList.add("hidden");
        handoverFileInput.value = "";
      }
    });
  }

  function renderRiderReceiptSection(job) {
    renderRiderHandoverSection(job);
    const sec = document.getElementById("active-job-receipt-section");
    const previewWrap = document.getElementById("rider-receipt-preview-wrap");
    const imgPreview = document.getElementById("rider-receipt-img-preview");
    const linkPreview = document.getElementById("rider-receipt-preview-link");
    const badge = document.getElementById("rider-receipt-status-badge");
    const btnText = document.getElementById("rider-receipt-btn-text");

    if (!sec) return;
    if (!job) {
      sec.classList.add("hidden");
      return;
    }
    const svc = String(job.service_type || "").toLowerCase();
    if (svc === "pahatud" || svc === "pakuha" || svc === "tour_guide" || svc === "tour") {
      sec.classList.add("hidden");
      sec.style.display = "none";
      return;
    }
    sec.style.display = "";
    sec.classList.remove("hidden");
    const pIn = document.getElementById("rider-purchase-input");
    if (pIn && document.activeElement !== pIn) {
      pIn.value = Number(job.purchase_amount) > 0 ? String(job.purchase_amount) : "";
    }
    const pNote = document.getElementById("rider-purchase-note");
    if (pNote) {
      const b = Number(job.estimated_budget) || 0;
      pNote.textContent = (Number(job.purchase_amount) > 0
        ? `Sent: ₱${Number(job.purchase_amount).toFixed(2)}. You can update this amount if needed.`
        : "Visible to the customer and automatically added to the total amount due.")
        + (b > 0 ? ` Customer budget: ₱${Math.round(b)}.` : "");
    }

    if (job.receipt_url) {
      if (previewWrap) previewWrap.classList.remove("hidden");
      if (imgPreview) imgPreview.src = job.receipt_url;
      if (linkPreview) linkPreview.href = job.receipt_url;
      if (badge) {
        badge.textContent = "✅ Receipt Uploaded";
        badge.style.background = "#dcfce7";
        badge.style.color = "#15803d";
      }
      if (btnText) btnText.textContent = "Replace Photo";
    } else {
      if (previewWrap) previewWrap.classList.add("hidden");
      if (imgPreview) imgPreview.src = "";
      if (linkPreview) linkPreview.href = "#";
      if (badge) {
        badge.textContent = "No Receipt Yet";
        badge.style.background = "#e2e8f0";
        badge.style.color = "#475569";
      }
      if (btnText) btnText.textContent = "Take / Upload Receipt";
    }
  }

  const receiptFileInput = document.getElementById("rider-receipt-file-input");
  const receiptSpinner = document.getElementById("rider-receipt-uploading-spinner");
  if (receiptFileInput) {
    receiptFileInput.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file || !activeJob) return;

      if (receiptSpinner) receiptSpinner.classList.remove("hidden");

      try {
        const dataUrl = await resizeImageToDataUrl(file, 1200, 1200, 0.82);

        const res = await fetch(`/api/bookings/${activeJob.id}/receipt`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ receipt_image: dataUrl }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Failed to upload receipt.");

        activeJob.receipt_url = data.receipt_url;
        renderRiderReceiptSection(activeJob);
        pollRiderChat();
        if ("vibrate" in navigator) {
          try { navigator.vibrate([150, 80, 150]); } catch (_) {}
        }
        alert("✅ Receipt / proof of purchase photo uploaded successfully!");
      } catch (err) {
        alert("Error uploading receipt: " + err.message);
      } finally {
        if (receiptSpinner) receiptSpinner.classList.add("hidden");
        receiptFileInput.value = "";
      }
    });
  }

  function resizeImageToDataUrl(file, maxWidth, maxHeight, quality) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = reject;
      reader.onload = (readerEvent) => {
        const img = new Image();
        img.onerror = reject;
        img.onload = () => {
          let width = img.width;
          let height = img.height;
          if (width > maxWidth || height > maxHeight) {
            if (width > height) {
              height = Math.round((height * maxWidth) / width);
              width = maxWidth;
            } else {
              width = Math.round((width * maxHeight) / height);
              height = maxHeight;
            }
          }
          const canvas = document.createElement("canvas");
          canvas.width = width;
          canvas.height = height;
          const ctx = canvas.getContext("2d");
          ctx.drawImage(img, 0, 0, width, height);
          resolve(canvas.toDataURL("image/jpeg", quality));
        };
        img.src = readerEvent.target.result;
      };
      reader.readAsDataURL(file);
    });
  }

  async function checkActiveJob() {
    if (!currentRider) return;
    const prevJob = activeJob ? Object.assign({}, activeJob) : null;
    try {
      const res = await fetch(`/api/rider/active-job${riderQuerySuffix()}`);
      const data = await res.json();
      activeJob = data.job;

      // Auto-Sync: if server auto-offlined rider due to idle timeout (>15 mins without GPS ping)
      if (data.is_online !== undefined && onlineToggle) {
        const serverOnline = data.is_online === 1;
        if (onlineToggle.checked !== serverOnline) {
          onlineToggle.checked = serverOnline;
          updateOnlineBadge(serverOnline);
          if (currentRider) currentRider.is_online = serverOnline ? 1 : 0;
          if (!serverOnline) {
            releaseRiderWakeLock();
            const idleBanner = document.getElementById("rider-idle-timeout-banner");
            if (idleBanner) {
              idleBanner.classList.remove("hidden");
            }
            if (jobsFeedList) {
              jobsFeedList.innerHTML = `<div class="empty-state">You were automatically set offline due to 15 minutes without a GPS update.<br><strong style="color:#d97706;">Turn the switch above back ON</strong> when you are ready to accept bookings.</div>`;
              if (jobsCountPill) jobsCountPill.textContent = "0";
            }
          }
        }
      }

      if (activeJob) {
        requestRiderWakeLock();
      } else if (prevJob && prevJob.booking_code) {
        let alreadyPopped = false;
        try {
          alreadyPopped = sessionStorage.getItem(`ccrc_rider_receipt_seen_${prevJob.booking_code}`) === "1";
        } catch (_) {}
        if (!alreadyPopped) {
          fetch(`/api/bookings/track/${encodeURIComponent(prevJob.booking_code)}`)
            .then((r) => (r.ok ? r.json() : null))
            .then((td) => {
              if (td && td.booking && td.booking.status === "completed") {
                openRiderReceiptModal(Object.assign({}, prevJob, td.booking, { status: "completed" }));
              }
            })
            .catch(() => {});
        }
      }
      const scheduledJobs = data.scheduled_jobs || [];
      renderScheduledJobs(scheduledJobs);
      renderActiveJobCard(activeJob);
    } catch (_) {}
  }

  function renderScheduledJobs(jobs) {
    const card = document.getElementById("rider-scheduled-card");
    const countEl = document.getElementById("rider-scheduled-count");
    const listEl = document.getElementById("rider-scheduled-list");
    const banner = document.getElementById("advance-reminder-banner");
    const bannerTitle = document.getElementById("reminder-banner-title");
    const bannerSub = document.getElementById("reminder-banner-sub");
    const bannerBtn = document.getElementById("reminder-start-btn");

    if (!card || !listEl) return;

    if (!jobs || !jobs.length) {
      card.classList.add("hidden");
      if (banner) banner.classList.add("hidden");
      return;
    }

    card.classList.remove("hidden");
    if (countEl) countEl.textContent = jobs.length;

    let dueSoonJob = null;
    listEl.innerHTML = jobs.map(j => {
      let timeStr = j.scheduled_at;
      try {
        timeStr = new Date(j.scheduled_at).toLocaleString([], {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'});
      } catch(_) {}

      const mins = j.minutes_left;
      let countdownBadge = "";
      if (mins !== null && mins !== undefined) {
        if (mins <= 0) {
          countdownBadge = `<span style="background:#dc2626;color:white;padding:2px 8px;border-radius:10px;font-size:0.75rem;font-weight:700;">🚨 DUE NOW</span>`;
          dueSoonJob = j;
        } else if (mins <= 30) {
          countdownBadge = `<span style="background:#ea580c;color:white;padding:2px 8px;border-radius:10px;font-size:0.75rem;font-weight:700;">⏰ Due in ${mins} mins</span>`;
          if (!dueSoonJob) dueSoonJob = j;
        } else {
          const hours = Math.floor(mins / 60);
          const remMins = mins % 60;
          countdownBadge = `<span style="background:#0284c7;color:white;padding:2px 8px;border-radius:10px;font-size:0.75rem;">📅 in ${hours > 0 ? hours + 'h ' : ''}${remMins}m</span>`;
        }
      }

      const isTourSched = ["tour_guide", "tour"].includes(String(j.service_type || "").toLowerCase());
      const schedSvcLabel = isTourSched ? "🏝️ 1-DAY TOUR GUIDE" : j.service_type.toUpperCase();
      return `
        <div style="background:white;padding:12px;border:1px solid ${isTourSched ? '#0d9488' : '#cbd5e1'};border-radius:10px;display:grid;gap:6px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <div>
              <strong style="font-family:monospace;font-size:0.95rem;">${escapeHtml(j.booking_code)}</strong>
              <span class="badge badge-accent" style="font-size:0.75rem;margin-left:4px;${isTourSched ? 'background:#0f766e;color:#fff;' : ''}">${escapeHtml(schedSvcLabel)}</span>
            </div>
            ${countdownBadge}
          </div>
          <div style="font-size:0.84rem;color:#334155;">
            <div>📅 <strong>Pickup Time:</strong> ${timeStr}</div>
            <div>🟢 <strong>From:</strong> ${escapeHtml(j.pickup_address)}</div>
            <div>🏁 <strong>To:</strong> ${escapeHtml(j.dropoff_address)}</div>
            <div>👤 <strong>Passenger:</strong> ${escapeHtml(j.customer_name)} (${escapeHtml(j.customer_phone)})</div>
            <div style="font-weight:700;color:${isTourSched ? '#0f766e' : 'var(--primary)'};margin-top:2px;">${isTourSched ? '1-Day Fixed Package' : 'Fare'}: ₱${Math.round(j.fare_amount).toLocaleString()}</div>
          </div>
          <div style="display:flex;gap:8px;margin-top:4px;">
            <a href="tel:${escapeHtml(j.customer_phone)}" class="btn btn-sm btn-outline" style="padding:4px 10px;font-size:0.78rem;">📞 Call</a>
            <a href="sms:${escapeHtml(j.customer_phone)}" class="btn btn-sm btn-outline" style="padding:4px 10px;font-size:0.78rem;">💬 SMS</a>
            <button type="button" class="btn btn-sm btn-primary" style="padding:4px 12px;font-size:0.78rem;margin-left:auto;" onclick="startScheduledJobNow(${j.id})">
              🚀 Start Trip Now
            </button>
          </div>
        </div>
      `;
    }).join("");

    if (dueSoonJob && banner) {
      banner.classList.remove("hidden");
      if (bannerTitle) bannerTitle.textContent = `🚨 UPCOMING ADVANCE TRIP: ${dueSoonJob.booking_code}!`;
      if (bannerSub) bannerSub.textContent = `Pickup at ${dueSoonJob.pickup_address} ${dueSoonJob.minutes_left > 0 ? `in ~${dueSoonJob.minutes_left} minutes!` : 'NOW!'} Customer: ${dueSoonJob.customer_name}`;
      if (bannerBtn) bannerBtn.onclick = () => startScheduledJobNow(dueSoonJob.id);

      const nowTs = Date.now();
      if (nowTs - lastReminderChimeTime > 240000) {
        lastReminderChimeTime = nowTs;
        if (window.playDispatchChime) window.playDispatchChime();
        if (navigator.vibrate) try { navigator.vibrate([300, 150, 300, 150, 500]); } catch(_) {}
        if ("Notification" in window && Notification.permission === "granted") {
          try {
            new Notification(`CCRC Reminder: Advance Trip in ${dueSoonJob.minutes_left} mins!`, {
              body: `${dueSoonJob.booking_code} pickup at ${dueSoonJob.pickup_address} for ${dueSoonJob.customer_name}`,
              icon: "/static/icons/logo.png"
            });
          } catch(_) {}
        }
      }
    } else if (banner) {
      banner.classList.add("hidden");
    }
  }

  function showRiderTripStatusPopup(job, statusOverride) {
    if (!job || typeof window.ccrcShowTripStatusPopup !== "function") return;
    const st = statusOverride || job.status || "accepted";
    if (st !== "accepted" && st !== "in_progress") return;
    const custName = job.customer_name || "Customer";
    const fareVal = Number(job.fare_amount || 0);
    const fareText = fareVal > 0 ? `Fare: ₱${Math.round(fareVal)}` : "";
    const isTransit = st === "in_progress";

    window.ccrcShowTripStatusPopup({
      onceKey: `rider:${job.booking_code || job.id}:${st}`,
      force: true,
      variant: isTransit ? "in_progress" : "accepted",
      badge: isTransit ? "IN TRANSIT • HEADING TO DESTINATION" : "BOOKING ACCEPTED • HEADING NOW",
      title: isTransit ? "You Are Heading to Destination!" : "Booking Accepted — Heading to Destination!",
      message: isTransit
        ? `Customer status updated — you are now heading directly to ${custName}'s destination.`
        : `You accepted ${custName}'s booking! Your status is now set to heading to pickup & destination, and the customer has been notified.`,
      avatarUrl: job.customer_avatar || "",
      personLabel: "Passenger",
      personName: custName,
      personValue: job.customer_phone ? `${custName} (${job.customer_phone})` : custName,
      pickup: job.pickup_address || "",
      dropoff: job.dropoff_address || "",
      bookingCode: job.booking_code || "",
      fareText,
      ctaLabel: isTransit ? "OK, Continue Trip" : "OK, Start Trip",
      chime: false,
      onPrimary: function() {
        if (activeJobBox && !activeJobBox.classList.contains("hidden")) {
          activeJobBox.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      },
    });
  }

  window.startScheduledJobNow = async function(bookingId) {
    if (!currentRider) return;
    if (!confirm("Are you ready to activate this scheduled trip now?")) return;
    try {
      const res = await fetch(`/api/bookings/${bookingId}/start-now`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rider_id: currentRider.id, rider_phone: currentRider.phone || "" }),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        if (data.job) {
          activeJob = data.job;
          renderActiveJobCard(data.job);
          showRiderTripStatusPopup(data.job, "accepted");
        }
        checkActiveJob();
      } else {
        alert(data.error || "Could not activate trip.");
      }
    } catch (_) {
      alert("Network error activating trip.");
    }
  };

  if (jobInProgressBtn) {
    jobInProgressBtn.addEventListener("click", async () => {
      if (!activeJob) return;
      const origLabel = jobInProgressBtn.dataset.origLabel || jobInProgressBtn.textContent || "🚀 Mark In Progress / Picked Up";
      jobInProgressBtn.dataset.origLabel = origLabel;
      jobInProgressBtn.disabled = true;
      jobInProgressBtn.textContent = "Updating status...";
      try {
        const res = await fetch(`/api/bookings/${activeJob.id}/status`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: "in_progress" }),
        });
        const data = await res.json().catch(() => null);
        if (res.ok) {
          const srvJob = (data && (data.job || data.booking)) || {};
          const updatedJob = Object.assign({}, activeJob, srvJob, { status: "in_progress" });
          activeJob = updatedJob;
          showRiderTripStatusPopup(updatedJob, "in_progress");
          checkActiveJob();
          fetchCoRiders();
        } else {
          jobInProgressBtn.textContent = origLabel;
          alert((data && data.error) || "Could not update trip status. Please try again.");
        }
      } catch (_) {
        jobInProgressBtn.textContent = origLabel;
        alert("Network error while updating trip status. Please try again.");
      }
      jobInProgressBtn.disabled = false;
    });
  }

  let lastReceiptJob = null;

  function syncRiderLastReceiptBanner(job) {
    const bar = document.getElementById("rider-last-receipt-bar");
    const sumEl = document.getElementById("rider-last-receipt-summary");
    if (!bar) return;
    if (!job || String(job.status || "").toLowerCase() !== "completed") {
      return;
    }
    const totalN = Number(job.fare_amount || 0) + Number(job.purchase_amount || 0);
    if (sumEl) {
      sumEl.textContent = `${job.booking_code || ""} • ${job.customer_name || "Passenger"} • ₱${totalN.toLocaleString("en-PH", { minimumFractionDigits: Number(job.purchase_amount || 0) > 0 ? 2 : 0, maximumFractionDigits: 2 })}`;
    }
    bar.classList.remove("hidden");
  }

  try {
    const savedLast = sessionStorage.getItem("ccrc_rider_last_receipt");
    if (savedLast) {
      lastReceiptJob = JSON.parse(savedLast);
      syncRiderLastReceiptBanner(lastReceiptJob);
    }
  } catch (_) {}

  window.closeRiderReceiptModal = function() {
    const modal = document.getElementById("rider-receipt-modal");
    if (!modal) return;
    modal.classList.add("hidden");
    modal.style.display = "none";
  };

  function openRiderReceiptModal(jobObj) {
    const job = jobObj || activeJob || lastReceiptJob;
    const modal = document.getElementById("rider-receipt-modal");
    if (!job || !modal) return;
    if (typeof window.closeRiderChatModal === "function") {
      try { window.closeRiderChatModal(); } catch (_) {}
    }
    lastReceiptJob = Object.assign({}, job);
    const isComp = String(job.status || "").toLowerCase() === "completed";
    if (isComp) {
      try {
        sessionStorage.setItem("ccrc_rider_last_receipt", JSON.stringify(lastReceiptJob));
        if (job.booking_code) sessionStorage.setItem(`ccrc_rider_receipt_seen_${job.booking_code}`, "1");
      } catch (_) {}
      syncRiderLastReceiptBanner(lastReceiptJob);
    }

    const codeEl = document.getElementById("r-modal-code");
    const custEl = document.getElementById("r-modal-customer");
    const srvEl = document.getElementById("r-modal-service");
    const kmEl = document.getElementById("r-modal-km");
    const payEl = document.getElementById("r-modal-payment");
    const totEl = document.getElementById("r-modal-total");
    const pickupEl = document.getElementById("r-modal-pickup");
    const dropoffEl = document.getElementById("r-modal-dropoff");
    const dtEl = document.getElementById("r-modal-datetime");
    const statusPill = document.getElementById("r-modal-status-pill");
    const fbEl = document.getElementById("rider-receipt-dl-feedback");

    if (fbEl) fbEl.classList.add("hidden");
    if (codeEl) codeEl.textContent = job.booking_code || "CCRC-0000";
    if (custEl) custEl.textContent = `${job.customer_name || ''}${job.customer_phone ? ` (${job.customer_phone})` : ''}`;
    if (pickupEl) pickupEl.textContent = job.pickup_address || "Camiguin Island";
    if (dropoffEl) dropoffEl.textContent = job.dropoff_address || "Camiguin Island";
    if (dtEl) {
      dtEl.textContent = typeof window.ccrcFormatReceiptDateTime === "function"
        ? window.ccrcFormatReceiptDateTime(job.completed_at || job.updated_at || job.created_at)
        : String(job.completed_at || job.created_at || "").slice(0, 16).replace("T", " ");
    }
    if (statusPill) {
      statusPill.textContent = isComp ? "✓ TRIP COMPLETED • PAID" : "● LIVE TRIP RECEIPT";
      statusPill.classList.toggle("is-completed", isComp);
      statusPill.classList.toggle("is-live", !isComp);
    }

    const modalSvcRaw = String(job.service_type || "").toLowerCase();
    const isTourModal = ["tour_guide", "tour"].includes(modalSvcRaw);
    const isSurpriseModal = ["surprise", "surprise_delivery"].includes(modalSvcRaw);
    if (srvEl) srvEl.textContent = isTourModal ? "🏝️ 1-DAY TOUR GUIDE" : (isSurpriseModal ? "🎁 SURPRISE DELIVERY" : (job.service_type || "pahatud").toUpperCase());
    if (kmEl) kmEl.textContent = isTourModal ? "1 Full Day (Fixed Package)" : `${job.estimated_km || 0} km`;
    if (payEl) payEl.textContent = (job.payment_method || "CASH").toUpperCase();

    const fareN = Number(job.fare_amount || 0);
    const boughtN = Number(job.purchase_amount || 0);
    if (totEl) {
      totEl.textContent = boughtN > 0
        ? `₱${(fareN + boughtN).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
        : `₱${fareN.toLocaleString("en-PH")}`;
    }
    const fareRow = document.getElementById("r-modal-fare-row");
    const buyRow = document.getElementById("r-modal-purchase-row");
    if (boughtN > 0) {
      const fe = document.getElementById("r-modal-fare");
      const be = document.getElementById("r-modal-purchase");
      if (fe) fe.textContent = `₱${fareN.toLocaleString("en-PH")}`;
      if (be) be.textContent = `₱${boughtN.toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
      fareRow?.classList.remove("hidden");
      buyRow?.classList.remove("hidden");
    } else {
      fareRow?.classList.add("hidden");
      buyRow?.classList.add("hidden");
    }

    const riderEl = document.getElementById("r-modal-rider");
    const plateEl = document.getElementById("r-modal-plate");
    const plateRow = document.getElementById("r-modal-plate-row");
    if (riderEl) riderEl.textContent = job.rider_name || (currentRider && currentRider.name) || "-";
    const plateVal = job.rider_plate || (currentRider && currentRider.plate_number) || "";
    if (plateEl) plateEl.textContent = plateVal || "-";
    if (plateRow) plateRow.classList.toggle("hidden", !plateVal);

    const origFareRow = document.getElementById("r-modal-orig-fare-row");
    const origFareEl = document.getElementById("r-modal-orig-fare");
    const promoRow = document.getElementById("r-modal-promo-row");
    const promoLabel = document.getElementById("r-modal-promo-label");
    const promoDiscount = document.getElementById("r-modal-discount");
    const discN = Number(job.discount_amount || 0);
    if (discN > 0) {
      if (origFareEl) origFareEl.textContent = `₱${Math.round(fareN + discN).toLocaleString("en-PH")}`;
      if (promoLabel) promoLabel.textContent = job.promo_code ? `Voucher (${job.promo_code}):` : "Fare Discount:";
      if (promoDiscount) promoDiscount.textContent = `-₱${Math.round(discN).toLocaleString("en-PH")}`;
      origFareRow?.classList.remove("hidden");
      promoRow?.classList.remove("hidden");
    } else {
      origFareRow?.classList.add("hidden");
      promoRow?.classList.add("hidden");
    }

    const imgWrap = document.getElementById("r-modal-receipt-img-wrap");
    const imgLink = document.getElementById("r-modal-receipt-img-link");
    const imgEl = document.getElementById("r-modal-receipt-img");
    if (job.receipt_url) {
      if (imgWrap) imgWrap.classList.remove("hidden");
      if (imgLink) imgLink.href = job.receipt_url;
      if (imgEl) imgEl.src = job.receipt_url;
    } else {
      if (imgWrap) imgWrap.classList.add("hidden");
    }

    if (typeof window.ccrcCloseTripStatusPopup === "function") {
      try { window.ccrcCloseTripStatusPopup(); } catch (_) {}
    }
    modal.style.display = "flex";
    modal.style.zIndex = "10080";
    modal.classList.remove("hidden");
    const card = modal.querySelector(".modal-card");
    if (card) card.scrollTop = 0;
  }
  window.openRiderReceiptModal = openRiderReceiptModal;

  const riderReopenLastReceiptBtn = document.getElementById("rider-reopen-last-receipt-btn");
  if (riderReopenLastReceiptBtn) {
    riderReopenLastReceiptBtn.addEventListener("click", () => {
      if (lastReceiptJob) openRiderReceiptModal(lastReceiptJob);
    });
  }

  async function executeCompleteActiveJob() {
    if (!activeJob || !jobCompleteBtn) return;
    const origLabel = jobCompleteBtn.dataset.origLabel || jobCompleteBtn.textContent || "✅ Complete Trip";
    jobCompleteBtn.dataset.origLabel = origLabel;
    jobCompleteBtn.disabled = true;
    jobCompleteBtn.textContent = "Completing trip...";
    const snapshotBeforeClear = Object.assign({}, activeJob);
    try {
      const res = await fetch(`/api/bookings/${activeJob.id}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: "completed" }),
      });
      const data = await res.json().catch(() => null);
      if (res.ok) {
        const srvJob = (data && (data.job || data.booking)) || {};
        const completedJob = Object.assign(
          {},
          snapshotBeforeClear,
          srvJob,
          { status: "completed", completed_at: srvJob.completed_at || new Date().toISOString() }
        );
        if (window.playDispatchChime) {
          try { window.playDispatchChime(); } catch (_) {}
        }
        if ("vibrate" in navigator) {
          try { navigator.vibrate([160, 70, 160]); } catch (_) {}
        }
        activeJob = null;
        // Open official receipt IMMEDIATELY before background map/call cleanups
        openRiderReceiptModal(completedJob);
        try { resetRiderChat(null); } catch (_) {}
        try { syncRiderVoiceCall(null); } catch (_) {}
        try { if (activeJobBox) activeJobBox.classList.add("hidden"); } catch (_) {}
        try { renderJobOnRiderMap(null); } catch (_) {}
        try { fetchAvailableJobs(); } catch (_) {}
        try { fetchCoRiders(); } catch (_) {}
        try { loadRiderTransactions(); } catch (_) {}
      } else {
        jobCompleteBtn.textContent = origLabel;
        alert((data && data.error) || "Could not complete trip. Please try again.");
      }
    } catch (_) {
      jobCompleteBtn.textContent = origLabel;
      alert("Network error while completing trip. Please try again.");
    }
    jobCompleteBtn.disabled = false;
    jobCompleteBtn.textContent = origLabel;
  }

  // Proof of Handover Prompt Modal wiring for Surprise Delivery & Errands
  const handoverPromptModal = document.getElementById("rider-handover-prompt-modal");
  const closeHandoverPromptBtn = document.getElementById("close-handover-prompt-btn");
  const handoverModalFile = document.getElementById("rider-handover-modal-file");
  const handoverModalRecipient = document.getElementById("rider-handover-modal-recipient");
  const handoverModalPreviewWrap = document.getElementById("rider-handover-modal-preview-wrap");
  const handoverModalPreview = document.getElementById("rider-handover-modal-preview");
  const handoverModalFeedback = document.getElementById("rider-handover-modal-feedback");
  const handoverModalCompleteBtn = document.getElementById("rider-handover-complete-now-btn");
  const handoverModalCopy = document.getElementById("rider-handover-modal-copy");
  const handoverModalSnapLabel = document.getElementById("rider-handover-modal-snap-label");

  function openHandoverPromptModal(job) {
    if (!handoverPromptModal) return;
    const svc = String(job.service_type || "").toLowerCase();
    const isSurprise = (svc === "surprise" || svc === "surprise_delivery");
    if (handoverModalCopy) {
      handoverModalCopy.textContent = isSurprise
        ? "🎁 This is a Surprise Delivery! Snap a handover photo of the recipient with the gift/cake/flowers so the sender gets instant verified proof."
        : "📦 This is an Errand / Courier delivery. Snap a quick handover photo so the customer gets verified proof of delivery.";
    }
    if (handoverModalRecipient) {
      handoverModalRecipient.value = document.getElementById("rider-handover-recipient")?.value || job.handover_recipient_name || "";
    }
    if (handoverModalPreviewWrap) handoverModalPreviewWrap.classList.add("hidden");
    if (handoverModalFeedback) handoverModalFeedback.classList.add("hidden");
    if (handoverModalSnapLabel) handoverModalSnapLabel.textContent = "Snap / Upload Proof of Handover";
    if (handoverModalCompleteBtn) {
      handoverModalCompleteBtn.textContent = "Skip Photo & Complete Delivery";
      handoverModalCompleteBtn.classList.remove("has-photo");
    }
    handoverPromptModal.classList.remove("hidden");
  }

  if (closeHandoverPromptBtn && handoverPromptModal) {
    closeHandoverPromptBtn.addEventListener("click", () => handoverPromptModal.classList.add("hidden"));
  }
  if (handoverModalFile) {
    handoverModalFile.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file || !activeJob) return;
      if (handoverModalFeedback) {
        handoverModalFeedback.textContent = "⏳ Uploading handover proof photo...";
        handoverModalFeedback.style.background = "#f0f9ff";
        handoverModalFeedback.style.color = "#0369a1";
        handoverModalFeedback.classList.remove("hidden");
      }
      try {
        const recName = handoverModalRecipient ? handoverModalRecipient.value : "";
        const saved = await uploadRiderHandoverPhoto(file, recName);
        if (saved && saved.handover_photo_url) {
          if (handoverModalPreview) handoverModalPreview.src = saved.handover_photo_url;
          if (handoverModalPreviewWrap) handoverModalPreviewWrap.classList.remove("hidden");
          if (handoverModalFeedback) {
            handoverModalFeedback.textContent = "✅ Handover photo verified & sent to customer!";
            handoverModalFeedback.style.background = "#dcfce7";
            handoverModalFeedback.style.color = "#15803d";
          }
          if (handoverModalSnapLabel) handoverModalSnapLabel.textContent = "Replace Handover Photo";
          if (handoverModalCompleteBtn) {
            handoverModalCompleteBtn.textContent = "✓ Complete Delivery Now (With Photo)";
            handoverModalCompleteBtn.classList.add("has-photo");
          }
        }
      } catch (err) {
        if (handoverModalFeedback) {
          handoverModalFeedback.textContent = "⚠️ " + (err.message || "Upload failed. Try again or skip.");
          handoverModalFeedback.style.background = "#fef2f2";
          handoverModalFeedback.style.color = "#b91c1c";
        }
      } finally {
        handoverModalFile.value = "";
      }
    });
  }
  if (handoverModalCompleteBtn) {
    handoverModalCompleteBtn.addEventListener("click", async () => {
      if (handoverPromptModal) handoverPromptModal.classList.add("hidden");
      await executeCompleteActiveJob();
    });
  }

  if (jobCompleteBtn) {
    jobCompleteBtn.addEventListener("click", async () => {
      if (!activeJob) return;
      if (isHandoverProofService(activeJob.service_type) && !activeJob.handover_photo_url && handoverPromptModal) {
        openHandoverPromptModal(activeJob);
        return;
      }
      if (!confirm("Are you sure this trip is completed and fare has been received?")) return;
      await executeCompleteActiveJob();
    });
  }

  // Rider enters the real purchase amount (e.g. lechon manok P275)
  const riderPurchaseBtn = document.getElementById("rider-purchase-btn");
  const riderPurchaseInput = document.getElementById("rider-purchase-input");
  if (riderPurchaseBtn && riderPurchaseInput) {
    riderPurchaseBtn.addEventListener("click", async () => {
      if (!activeJob) {
        alert("No active trip found.");
        return;
      }
      const amount = parseFloat(riderPurchaseInput.value);
      if (!isFinite(amount) || amount < 0) {
        alert("Please enter a valid amount (for example: 275).");
        return;
      }
      const budget = Number(activeJob.estimated_budget) || 0;
      if (budget > 0 && amount > budget && !confirm(`₱${amount.toFixed(2)} exceeds the customer's estimated budget (₱${Math.round(budget)}). Continue?`)) {
        return;
      }
      if (!confirm(`Send ₱${amount.toFixed(2)} as the purchased items total to the customer?`)) return;
      riderPurchaseBtn.disabled = true;
      try {
        const res = await fetch(`/api/bookings/${activeJob.id}/purchase`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ amount }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Failed to send amount.");
        activeJob.purchase_amount = data.purchase_amount;
        renderRiderReceiptSection(activeJob);
        updateRiderFareLabel(activeJob);
        alert(`✅ Sent to customer. Total amount due: ₱${Math.round(data.total_due)}`);
      } catch (err) {
        alert(err.message || "Failed to send amount.");
      } finally {
        riderPurchaseBtn.disabled = false;
      }
    });
  }

  const riderViewReceiptBtn = document.getElementById("rider-view-receipt-btn");
  const riderReceiptModal = document.getElementById("rider-receipt-modal");
  const riderDownloadReceiptBtn = document.getElementById("rider-download-receipt-btn");
  if (riderViewReceiptBtn && riderReceiptModal) {
    riderViewReceiptBtn.addEventListener("click", () => {
      if (!activeJob && !lastReceiptJob) {
        alert("No active trip found.");
        return;
      }
      openRiderReceiptModal(activeJob || lastReceiptJob);
    });
  }
  if (riderDownloadReceiptBtn) {
    riderDownloadReceiptBtn.addEventListener("click", () => {
      const job = lastReceiptJob || activeJob;
      if (!job || typeof window.ccrcDownloadReceiptPng !== "function") {
        window.print();
        return;
      }
      const svcRaw = String(job.service_type || "pahatud").toLowerCase();
      const isTour = svcRaw === "tour_guide" || svcRaw === "tour";
      const extraPax = String(job.item_notes || "").toLowerCase().includes("passenger +1");
      const svcLabels = {
        pahatud: "PAHATUD (PASSENGER)",
        padala: "PADALA (COURIER)",
        pabili: "PABILI (BUY-FOR-ME)",
        pasugo: "PASUGO (ERRAND)",
        pabayad: "PABAYAD (PORT & BILLS)",
        surprise: "SURPRISE DELIVERY",
        surprise_delivery: "SURPRISE DELIVERY",
        tour_guide: "1-DAY TOUR GUIDE",
        tour: "1-DAY TOUR GUIDE",
      };
      window.ccrcDownloadReceiptPng({
        role: "rider",
        status: job.status || "completed",
        bookingCode: job.booking_code || "",
        createdAt: job.created_at || "",
        completedAt: job.completed_at || job.updated_at || "",
        customerName: job.customer_name || "Customer",
        riderName: job.rider_name || (currentRider && currentRider.name) || "Club Rider",
        riderPlate: job.rider_plate || (currentRider && currentRider.plate_number) || "",
        serviceLabel: svcLabels[svcRaw] || svcRaw.toUpperCase(),
        isTour,
        distanceKm: job.estimated_km || 0,
        extraPassenger: extraPax,
        paymentMethod: job.payment_method || "CASH",
        promoCode: job.promo_code || "",
        discountAmount: Number(job.discount_amount || 0),
        fareAmount: Number(job.fare_amount || 0),
        purchaseAmount: Number(job.purchase_amount || 0),
        pickup: job.pickup_address || "",
        dropoff: job.dropoff_address || "",
        totalLabel: "TOTAL COLLECTED",
      }, "rider-receipt-dl-feedback");
    });
  }

  async function loadRiderTransactions() {
    if (!currentRider) return;
    try {
      const res = await fetch(`/api/rider/transactions${riderQuerySuffix()}`);
      if (!res.ok) return;
      const data = await res.json();
      const todayEl = document.getElementById("rider-today-earnings");
      const alltimeEl = document.getElementById("rider-alltime-earnings");
      const countEl = document.getElementById("rider-txns-count");

      if (todayEl) todayEl.textContent = `₱${data.today_earnings.toFixed(2)}`;
      if (alltimeEl) alltimeEl.textContent = `₱${data.all_time_earnings.toFixed(2)}`;
      if (countEl) countEl.textContent = data.total_transactions;

      const bodyEl = document.getElementById("rider-txns-modal-body");
      if (bodyEl) {
        if (!data.transactions.length) {
          bodyEl.innerHTML = `<div class="text-muted" style="text-align:center;padding:24px;">No completed transactions recorded yet.<br>Complete trips to build your earnings record!</div>`;
          return;
        }
        const txnMap = {};
        data.transactions.forEach((t) => {
          if (t && t.booking_code) txnMap[t.booking_code] = t;
        });
        bodyEl._txnMap = txnMap;

        bodyEl.innerHTML = `
          <div style="margin-bottom:12px;display:flex;justify-content:space-between;align-items:center;padding-bottom:8px;border-bottom:1px solid #e2e8f0;">
            <div><strong>Today:</strong> <span style="color:#16a34a;font-weight:700;">₱${data.today_earnings.toFixed(2)}</span></div>
            <div class="text-muted"><strong>Total:</strong> ₱${data.all_time_earnings.toFixed(2)}</div>
          </div>
          <div style="display:flex;flex-direction:column;gap:8px;">
            ${data.transactions.map(t => {
              const tSvcRaw = String(t.service_type || "").toLowerCase();
              const tIsTour = ["tour_guide", "tour"].includes(tSvcRaw);
              const tIsSurprise = ["surprise", "surprise_delivery"].includes(tSvcRaw);
              const tSvcLabel = tIsTour ? "🏝️ 1-DAY TOUR GUIDE" : (tIsSurprise ? "🎁 SURPRISE DELIVERY" : t.service_type.toUpperCase());
              const receiptBtnHtml = t.status === "completed" && t.booking_code
                ? `<button type="button" class="btn btn-sm btn-outline rider-txn-receipt-btn" data-code="${escapeHtml(t.booking_code)}" style="margin-top:5px;padding:3px 9px;font-size:0.72rem;font-weight:700;border-radius:7px;cursor:pointer;">🧾 Receipt</button>`
                : "";
              return `
              <div style="padding:10px 12px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <div>
                  <div style="font-weight:700;color:#0f172a;">${escapeHtml(t.booking_code)} &bull; ${escapeHtml(tSvcLabel)}</div>
                  <div class="text-muted" style="font-size:0.78rem;">Passenger: ${escapeHtml(t.customer_name)} ${t.customer_verified ? '🛡️✓' : ''}</div>
                  <div class="text-muted" style="font-size:0.75rem;">${t.created_at ? t.created_at.slice(0, 16).replace('T', ' ') : ''} &bull; <span style="text-transform:uppercase;">${escapeHtml(t.payment_method || 'CASH')}</span></div>
                </div>
                <div style="text-align:right;flex-shrink:0;">
                  <strong style="color:var(--primary);font-size:1.05rem;">₱${Math.round(t.amount).toLocaleString()}</strong>
                  <div><span class="badge ${t.status === 'completed' ? 'badge-success' : 'badge-warning'}" style="font-size:0.7rem;">${escapeHtml(t.status)}</span></div>
                  ${receiptBtnHtml}
                </div>
              </div>
            `;
            }).join("")}
          </div>
        `;
      }
    } catch (_) {}
  }

  const riderTxnsBody = document.getElementById("rider-txns-modal-body");
  if (riderTxnsBody) {
    riderTxnsBody.addEventListener("click", async (e) => {
      const btn = e.target.closest(".rider-txn-receipt-btn");
      if (!btn) return;
      const code = btn.getAttribute("data-code");
      if (!code) return;
      const fallbackTxn = (riderTxnsBody._txnMap && riderTxnsBody._txnMap[code]) || {};
      const txModal = document.getElementById("rider-transactions-modal");
      if (txModal) txModal.classList.add("hidden");
      try {
        const res = await fetch(`/api/bookings/track/${encodeURIComponent(code)}`);
        if (res.ok) {
          const td = await res.json();
          if (td && td.booking) {
            openRiderReceiptModal(Object.assign({}, fallbackTxn, td.booking, { status: td.booking.status || "completed" }));
            return;
          }
        }
      } catch (_) {}
      openRiderReceiptModal(Object.assign({}, fallbackTxn, {
        booking_code: code,
        fare_amount: fallbackTxn.amount || 0,
        rider_name: (currentRider && currentRider.name) || "",
        rider_plate: (currentRider && currentRider.plate_number) || "",
        status: "completed",
      }));
    });
  }

  const openRiderTxnsBtn = document.getElementById("open-rider-txns-btn");
  const riderTxnsModal = document.getElementById("rider-transactions-modal");
  if (openRiderTxnsBtn && riderTxnsModal) {
    openRiderTxnsBtn.addEventListener("click", () => {
      loadRiderTransactions();
      riderTxnsModal.classList.remove("hidden");
    });
  }

  function riderQuerySuffix() {
    if (!currentRider) return "";
    const p = encodeURIComponent(currentRider.phone || "");
    return `?rider_id=${currentRider.id}&rider_phone=${p}`;
  }

  async function fetchAvailableJobs() {
    if (!onlineToggle.checked) return;
    try {
      const res = await fetch(`/api/rider/available-jobs${riderQuerySuffix()}`);
      if (!res.ok) return;
      const data = await res.json();
      const jobs = data.jobs || [];

      jobsCountPill.textContent = jobs.length;

      let hasNewJob = false;
      jobs.forEach((j) => {
        if (!knownJobIds.has(j.id)) {
          hasNewJob = true;
          knownJobIds.add(j.id);
        }
      });

      if (hasNewJob) {
        if (window.playDispatchChime) {
          window.playDispatchChime();
        } else if ("vibrate" in navigator) {
          try { navigator.vibrate([400, 150, 400, 150, 800]); } catch (_) {}
        }
        const firstJob = jobs[0];
        if (firstJob && window.ccrcNotify) {
          const firstSvcRaw = String(firstJob.service_type || "").toLowerCase();
          const isFirstTour = ["tour_guide", "tour"].includes(firstSvcRaw);
          const isFirstSurprise = ["surprise", "surprise_delivery"].includes(firstSvcRaw);
          const isFirstExtraPax = String(firstJob.item_notes || "").toLowerCase().includes("passenger +1");
          const svc = isFirstTour
            ? "1-DAY TOUR GUIDE"
            : (isFirstSurprise ? "SURPRISE DELIVERY" : (isFirstExtraPax ? "PASSENGER +1 (×2)" : (firstJob.service_type || "Ride").toUpperCase()));
          const fare = Math.round(Number(firstJob.fare_amount) || 0);
          window.ccrcNotify(
            `${isFirstTour ? "🏝️" : (isFirstSurprise ? "🎁" : (isFirstExtraPax ? "👥" : "🛵"))} New CCRC ${svc} Request (₱${fare.toLocaleString()})!`,
            `From: ${firstJob.pickup_address} → To: ${firstJob.dropoff_address}`,
            { tag: `ccrc-new-job-${firstJob.id}`, url: "/rider" }
          );
        }
      }

      if (!jobs.length) {
        jobsFeedList.innerHTML = `
          <div class="empty-state">
            <span style="font-size:2rem;display:block;margin-bottom:6px;">📡</span>
            No bookings currently waiting in Camiguin.<br>
            <small class="text-muted">Your phone will chime with a sound alert when a customer books!</small>
          </div>
        `;
        return;
      }

      jobsFeedList.innerHTML = jobs
        .map(
          (j) => {
            const gSize = Number(j.group_size || 1);
            const gOpen = Number(j.group_open_count || 1);
            const gAssigned = Number(j.group_assigned_count || 0);
            const isGroup = gSize > 1;
            const jSvcRaw = String(j.service_type || "").toLowerCase();
            const isTourJob = ["tour_guide", "tour"].includes(jSvcRaw);
            const isSurpriseJob = ["surprise", "surprise_delivery"].includes(jSvcRaw);
            const isExtraPaxJob = !isTourJob && !isSurpriseJob && String(j.item_notes || "").toLowerCase().includes("passenger +1");
            const jobSvcLabel = isTourJob
              ? "🏝️ 1-DAY TOUR GUIDE"
              : (isSurpriseJob ? "🎁 SURPRISE DELIVERY" : (isExtraPaxJob ? "👥 PASSENGER +1" : j.service_type.toUpperCase()));
            const tourBanner = isTourJob
              ? `<div style="background:linear-gradient(135deg,#ecfeff 0%,#f0fdf4 100%);border:1.5px solid #0d9488;color:#0f766e;padding:6px 10px;border-radius:8px;font-size:0.79rem;font-weight:700;margin:6px 0;display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span>🏝️ 1-Day Tour Guide Fixed Package</span>
                  <span style="background:#0f766e;color:#fff;padding:2px 8px;border-radius:999px;font-size:0.72rem;">₱${Math.round(j.fare_amount).toLocaleString()} Fixed / Day</span>
                </div>`
              : "";
            const surpriseBanner = isSurpriseJob
              ? `<div style="background:linear-gradient(135deg,#fff1f2 0%,#fdf2f8 100%);border:1.5px solid #fb7185;color:#be123c;padding:6px 10px;border-radius:8px;font-size:0.79rem;font-weight:700;margin:6px 0;display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span>🎁 Surprise Delivery — Handle Cake / Flowers Carefully!</span>
                  <span style="background:#e11d48;color:#fff;padding:2px 8px;border-radius:999px;font-size:0.72rem;">${String(j.item_notes || "").toLowerCase().includes("secret") ? "🤫 Keep Secret" : "🎂 Special Care"}</span>
                </div>`
              : "";
            const extraPaxBanner = isExtraPaxJob
              ? `<div style="background:#fffbeb;border:1.5px solid #f59e0b;color:#92400e;padding:6px 10px;border-radius:8px;font-size:0.79rem;font-weight:700;margin:6px 0;display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span>⚠️ 👥 Passenger +1 (2 Passengers)</span>
                  <span style="background:#d97706;color:#fff;padding:2px 8px;border-radius:999px;font-size:0.72rem;">×2 Fare Applied</span>
                </div>`
              : "";
            const groupBanner = isGroup
              ? `<div style="background:#eff6ff;border:1px solid #93c5fd;color:#1e40af;padding:5px 9px;border-radius:8px;font-size:0.78rem;font-weight:700;margin:6px 0;display:flex;justify-content:space-between;align-items:center;">
                  <span>👥 ${isTourJob ? `Group Tour (${gSize} Tour Guides Needed)` : `Group Ride (${gSize} Riders Needed)`}</span>
                  <span style="background:#1d4ed8;color:#fff;padding:2px 8px;border-radius:999px;font-size:0.72rem;">${gOpen} of ${gSize} open (${gAssigned} joined)</span>
                </div>`
              : "";
            const acceptBtnHtml = (isGroup && j.rider_already_in_group)
              ? `<button type="button" class="btn btn-sm" disabled style="background:#dcfce7;color:#15803d;border:1px solid #86efac;font-weight:700;cursor:default;">✓ Already Joined Group</button>`
              : `<button type="button" class="btn btn-primary btn-sm accept-job-btn" data-id="${j.id}">${isGroup ? (isTourJob ? "Accept Tour Guide Slot 🏝️" : "Accept Group Slot 🛵") : (isTourJob ? "Accept 1-Day Tour Guide 🏝️" : (isSurpriseJob ? "Accept Surprise Delivery 🎁" : "Accept This Booking 🛵"))}</button>`;
            const cardBorder = isTourJob
              ? 'style="border-color:#0d9488;"'
              : (isSurpriseJob ? 'style="border-color:#fb7185;"' : (isExtraPaxJob ? 'style="border-color:#f59e0b;"' : ""));
            const badgeStyle = isTourJob
              ? 'style="background:#0f766e;color:#ffffff;"'
              : (isSurpriseJob ? 'style="background:#e11d48;color:#ffffff;"' : (isExtraPaxJob ? 'style="background:#d97706;color:#ffffff;"' : ""));
            return `
            <div class="job-card" data-job-id="${j.id}" ${cardBorder}>
              <div class="job-card-top">
                <span class="badge badge-accent" ${badgeStyle}>${escapeHtml(jobSvcLabel)}</span>
                <span class="job-fare-tag">₱${Math.round(j.fare_amount).toLocaleString()}${isTourJob ? " <small style='font-size:0.7rem;font-weight:700;color:#0f766e;'>/ 1-day fixed</small>" : (isExtraPaxJob ? " <small style='font-size:0.7rem;font-weight:700;color:#b45309;'>(×2 fare)</small>" : (isGroup ? " <small style='font-size:0.7rem;font-weight:600;'>/ rider</small>" : ""))}</span>
              </div>
              ${tourBanner}
              ${surpriseBanner}
              ${extraPaxBanner}
              ${groupBanner}
              <div class="job-route-preview">
                <div>🟢 <strong>${isSurpriseJob ? "Bakery / Shop" : "From"}:</strong> ${escapeHtml(j.pickup_address)}</div>
                <div>🏁 <strong>${isTourJob ? "Tour Route" : (isSurpriseJob ? "Recipient Drop-off" : "To")}:</strong> ${escapeHtml(j.dropoff_address)}</div>
                ${j.scheduled_at ? `<div style="background:#eff6ff;color:#1d4ed8;padding:4px 8px;border-radius:6px;font-size:0.8rem;font-weight:700;margin-top:6px;">📅 Scheduled Pickup: ${new Date(j.scheduled_at).toLocaleString([], {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'})}</div>` : ""}
                ${j.payment_method ? `<div style="font-size:0.78rem;color:#475569;margin-top:2px;">💳 Payment: <strong style="text-transform:uppercase;">${escapeHtml(j.payment_method)}</strong></div>` : ""}
                ${j.item_notes ? `<div style="margin-top:4px;color:${isSurpriseJob ? '#881337' : '#64748b'};font-size:0.82rem;${isSurpriseJob ? 'background:#fff1f2;padding:6px 8px;border-radius:8px;border:1px solid #fecdd3;' : ''}">${isTourJob ? "🗺️" : (isSurpriseJob ? "🎁" : "🛒")} <em>&ldquo;${escapeHtml(j.item_notes)}&rdquo;</em></div>` : ""}
                ${j.estimated_budget ? `<div style="color:#d97706;font-size:0.8rem;font-weight:700;">Advance Cash: ₱${j.estimated_budget}</div>` : ""}
              </div>
              <div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;flex-wrap:wrap;gap:8px;">
                <div>
                  <div class="text-muted" style="font-size:0.82rem;font-weight:600;display:flex;align-items:center;gap:6px;">${(typeof j.customer_avatar === "string" && j.customer_avatar.startsWith("/media/")) ? `<img src="${escapeHtml(j.customer_avatar)}" alt="" style="width:30px;height:30px;border-radius:50%;object-fit:cover;border:1.5px solid #fdba74;">` : "👤"} ${escapeHtml(j.customer_name)}</div>
                  ${j.customer_verified ? `
                    <span class="badge" style="background:#dcfce7;color:#15803d;font-size:0.72rem;font-weight:700;padding:2px 8px;border-radius:10px;border:1px solid #86efac;display:inline-flex;align-items:center;gap:4px;margin-top:2px;">
                      🛡️ Verified Passenger ✓ ${j.customer_total_rides > 0 ? `(${j.customer_total_rides} completed)` : ''}
                    </span>
                  ` : (j.customer_total_rides > 0 ? `
                    <span class="badge" style="background:#e0f2fe;color:#0369a1;font-size:0.72rem;padding:2px 6px;border-radius:8px;margin-top:2px;">
                      👍 Repeat Passenger (${j.customer_total_rides} rides)
                    </span>
                  ` : `
                    <span class="badge" style="background:#fef3c7;color:#b45309;font-size:0.72rem;padding:2px 6px;border-radius:8px;margin-top:2px;">
                      👤 First-Time Passenger
                    </span>
                  `)}
                </div>
                ${acceptBtnHtml}
              </div>
            </div>
          `;
          }
        )
        .join("");
    } catch (_) {}
  }

  if (jobsFeedList) {
    jobsFeedList.addEventListener("click", async (e) => {
      const btn = e.target.closest(".accept-job-btn");
      if (!btn || !currentRider) return;

      const jobId = btn.getAttribute("data-id");
      btn.disabled = true;
      btn.textContent = "Accepting...";

      try {
        const res = await fetch(`/api/bookings/${jobId}/accept`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rider_id: currentRider.id, rider_phone: currentRider.phone || "" }),
        });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.error || "Could not claim booking.");
        }

        if (window.playDispatchChime) window.playDispatchChime();
        if ("vibrate" in navigator) {
          try { navigator.vibrate([150, 80, 150]); } catch (_) {}
        }
        if (data.job) {
          activeJob = data.job;
          renderActiveJobCard(data.job);
          requestRiderWakeLock();
          showRiderTripStatusPopup(data.job, data.job.status);
        }
        checkActiveJob();
        fetchAvailableJobs();
        fetchCoRiders();
      } catch (err) {
        alert(err.message);
        fetchAvailableJobs();
      }
    });
  }

  if (refreshJobsBtn) {
    refreshJobsBtn.addEventListener("click", () => {
      fetchAvailableJobs();
      checkActiveJob();
      fetchCoRiders();
    });
  }

  function escapeHtml(str) {
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  const riderChatBox = document.getElementById("rider-chat-messages-box");
  const riderChatForm = document.getElementById("rider-chat-form");
  const riderChatInput = document.getElementById("rider-chat-input-field");
  const riderChatCustName = document.getElementById("rider-chat-cust-name");
  const riderChatEmptyHint = document.getElementById("rider-chat-empty-hint");
  const riderCannedBtns = document.querySelectorAll("#rider-canned-replies .canned-btn");
  const riderChatFab = document.getElementById("rider-chat-fab");
  const riderChatFabBadge = document.getElementById("rider-chat-fab-badge");
  const riderChatModal = document.getElementById("rider-chat-modal");
  const closeRiderChatBtn = document.getElementById("close-rider-chat-btn");
  let riderLastMessageId = 0;
  let riderChatPollTimer = null;
  let currentActiveJobId = null;
  let riderChatUnread = 0;

  function isRiderChatOpen() {
    return Boolean(riderChatModal && !riderChatModal.classList.contains("hidden"));
  }

  function renderRiderChatUnreadBadge() {
    if (!riderChatFabBadge || !riderChatFab) return;
    if (riderChatUnread > 0) {
      riderChatFabBadge.textContent = riderChatUnread > 9 ? "9+" : String(riderChatUnread);
      riderChatFabBadge.classList.remove("hidden");
      riderChatFab.classList.add("has-unread");
    } else {
      riderChatFabBadge.textContent = "0";
      riderChatFabBadge.classList.add("hidden");
      riderChatFab.classList.remove("has-unread");
    }
  }

  window.openRiderChatModal = function() {
    if (!riderChatModal || !activeJob) return;
    riderChatModal.style.display = "flex";
    riderChatModal.classList.remove("hidden");
    riderChatUnread = 0;
    renderRiderChatUnreadBadge();
    if (riderChatBox) {
      setTimeout(() => {
        riderChatBox.scrollTop = riderChatBox.scrollHeight;
      }, 30);
    }
  };

  window.closeRiderChatModal = function() {
    if (!riderChatModal) return;
    riderChatModal.classList.add("hidden");
    riderChatModal.style.display = "none";
  };

  if (riderChatFab) {
    riderChatFab.addEventListener("click", () => {
      if (isRiderChatOpen()) {
        window.closeRiderChatModal();
      } else {
        window.openRiderChatModal();
      }
    });
  }
  if (closeRiderChatBtn) {
    closeRiderChatBtn.addEventListener("click", () => window.closeRiderChatModal());
  }
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && isRiderChatOpen()) {
      window.closeRiderChatModal();
    }
  });

  function playRiderBeep() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(523.25, ctx.currentTime);
      osc.frequency.setValueAtTime(659.25, ctx.currentTime + 0.1);
      osc.frequency.setValueAtTime(783.99, ctx.currentTime + 0.2);
      gain.gain.setValueAtTime(0.2, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.4);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.4);
      if ("vibrate" in navigator) {
        navigator.vibrate([100, 60, 100]);
      }
    } catch (_) {}
  }

  function appendRiderChatMessage(msg, isSelf) {
    if (riderChatEmptyHint) riderChatEmptyHint.style.display = "none";

    const isSystem = (msg.sender_role === "system");
    const wrap = document.createElement("div");
    wrap.className = `chat-bubble-wrap ${isSystem ? "system" : (isSelf ? "self" : "other")}`;

    const sender = isSelf ? "You (Rider)" : (msg.sender_name || (isSystem ? "CCRC" : "Customer"));
    const roleIcon = isSystem ? "🔔" : (isSelf ? "🛵" : "👤");
    const timeStr = msg.created_at ? msg.created_at.slice(11, 16) : "";
    const bodyHtml = typeof window.ccrcRenderChatMessageHtml === "function"
      ? window.ccrcRenderChatMessageHtml(msg.message)
      : escapeHtml(msg.message);

    wrap.innerHTML = `
      <span class="chat-sender-label">${roleIcon} ${escapeHtml(sender)}</span>
      <div class="chat-bubble">
        ${bodyHtml}
        <span class="chat-time">${timeStr}</span>
      </div>
    `;

    riderChatBox.appendChild(wrap);
    riderChatBox.scrollTop = riderChatBox.scrollHeight;
  }

  async function pollRiderChat() {
    if (!activeJob) return;
    try {
      const res = await fetch(`/api/chat/${activeJob.id}/messages?after=${riderLastMessageId}`);
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.messages && data.messages.length > 0) {
        let incomingCount = 0;
        for (const msg of data.messages) {
          if (msg.id > riderLastMessageId) {
            riderLastMessageId = msg.id;
            const isSelf = (msg.sender_role === "rider");
            appendRiderChatMessage(msg, isSelf);
            if (!isSelf) incomingCount += 1;
          }
        }
        if (incomingCount > 0) {
          if (!isRiderChatOpen()) {
            riderChatUnread += incomingCount;
            renderRiderChatUnreadBadge();
          }
          playRiderBeep();
          const lastIncoming = data.messages[data.messages.length - 1];
          if (lastIncoming && window.ccrcNotify) {
            const notifBody = typeof window.ccrcFormatChatNotificationBody === "function"
              ? window.ccrcFormatChatNotificationBody(lastIncoming.message || "New chat message")
              : (lastIncoming.message || "New chat message");
            window.ccrcNotify(
              `💬 Message from ${lastIncoming.sender_name || "Customer"}`,
              notifBody,
              { tag: `ccrc-rider-chat-${activeJob.id}`, url: "/rider" }
            );
          }
        }
      }
    } catch (_) {}
  }

  async function sendRiderMessage(text) {
    if (!text || !text.trim() || !activeJob) return;
    const msgText = text.trim();
    if (riderChatInput) riderChatInput.value = "";

    try {
      const res = await fetch(`/api/chat/${activeJob.id}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sender_role: "rider",
          sender_name: currentRider ? currentRider.name : "Club Rider",
          message: msgText,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data && data.message) {
          if (data.message.id > riderLastMessageId) {
            riderLastMessageId = data.message.id;
            appendRiderChatMessage(data.message, true);
          }
        }
      }
    } catch (_) {}
  }

  const riderChatPhotoBtn = document.getElementById("rider-chat-photo-btn");
  const riderChatPhotoInput = document.getElementById("rider-chat-photo-input");
  if (riderChatPhotoBtn && riderChatPhotoInput) {
    riderChatPhotoBtn.addEventListener("click", () => {
      if (!activeJob) return;
      riderChatPhotoInput.click();
    });
    riderChatPhotoInput.addEventListener("change", async () => {
      if (!activeJob) return;
      const file = riderChatPhotoInput.files && riderChatPhotoInput.files[0];
      if (!file) return;
      riderChatPhotoBtn.disabled = true;
      riderChatPhotoBtn.textContent = "⏳";
      try {
        const dataUrl = typeof window.ccrcResizeImageFile === "function"
          ? await window.ccrcResizeImageFile(file, 1200, 1200, 0.82)
          : await resizeImageToDataUrl(file, 1200, 1200, 0.82);
        const caption = riderChatInput ? riderChatInput.value.trim() : "";
        if (riderChatInput && caption) riderChatInput.value = "";
        const res = await fetch(`/api/chat/${activeJob.id}/photo`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image: dataUrl, caption }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || "Failed to send photo.");
        if (data && data.message && data.message.id > riderLastMessageId) {
          riderLastMessageId = data.message.id;
          appendRiderChatMessage(data.message, true);
        }
      } catch (err) {
        alert(err.message || "Could not send photo. Please try again.");
      } finally {
        riderChatPhotoBtn.disabled = false;
        riderChatPhotoBtn.textContent = "📷";
        riderChatPhotoInput.value = "";
      }
    });
  }

  if (riderChatForm) {
    riderChatForm.addEventListener("submit", (e) => {
      e.preventDefault();
      if (riderChatInput) sendRiderMessage(riderChatInput.value);
    });
  }

  riderCannedBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const msg = btn.getAttribute("data-msg");
      if (msg) sendRiderMessage(msg);
    });
  });

  function resetRiderChat(job) {
    if (!job) {
      if (riderChatPollTimer) {
        clearInterval(riderChatPollTimer);
        riderChatPollTimer = null;
      }
      currentActiveJobId = null;
      riderChatUnread = 0;
      renderRiderChatUnreadBadge();
      window.closeRiderChatModal();
      if (riderChatFab) riderChatFab.classList.add("hidden");
      return;
    }
    if (riderChatFab) riderChatFab.classList.remove("hidden");
    if (currentActiveJobId !== job.id) {
      currentActiveJobId = job.id;
      riderLastMessageId = 0;
      riderChatUnread = 0;
      renderRiderChatUnreadBadge();
      if (riderChatBox) riderChatBox.innerHTML = "";
      if (riderChatEmptyHint) {
        riderChatEmptyHint.style.display = "block";
        riderChatBox.appendChild(riderChatEmptyHint);
      }
      if (riderChatCustName) riderChatCustName.textContent = job.customer_name || "Passenger";
    }
    pollRiderChat();
    if (!riderChatPollTimer) {
      riderChatPollTimer = setInterval(pollRiderChat, 2500);
    }
  }

  const coRidersList = document.getElementById("co-riders-list");
  const coRidersCountPill = document.getElementById("co-riders-count-pill");
  const toggleRadarMapBtn = document.getElementById("toggle-radar-map-btn");
  const radarMapContainer = document.getElementById("radar-map-container");
  const radarMapEl = document.getElementById("co-riders-radar-map");

  let radarMap = null;
  let radarMarkers = {};
  let radarStreetLayer = null;
  let radarSatGroup = null;
  let radarCurrentLayer = "street";

  function initRadarMap() {
    if (!radarMapEl || radarMap || typeof L === "undefined") return;
    const CAMIGUIN_BOUNDS = [
      [9.0500, 124.5800],
      [9.2900, 124.8300]
    ];

    radarMap = L.map(radarMapEl, {
      minZoom: 11,
      maxZoom: 19,
      maxBounds: CAMIGUIN_BOUNDS,
      maxBoundsViscosity: 1.0,
      bounceAtZoomLimits: true
    }).fitBounds(CAMIGUIN_BOUNDS);

    radarStreetLayer = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap',
    });

    const satImagery = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 19,
      attribution: 'Tiles &copy; Esri',
    });
    const satLabels = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 19,
      pane: "overlayPane",
    });
    radarSatGroup = L.layerGroup([satImagery, satLabels]);

    radarStreetLayer.addTo(radarMap);

    document.querySelectorAll("[data-radar-layer]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const layerType = btn.getAttribute("data-radar-layer");
        if (layerType === radarCurrentLayer) return;
        if (layerType === "satellite") {
          radarMap.removeLayer(radarStreetLayer);
          radarSatGroup.addTo(radarMap);
          radarCurrentLayer = "satellite";
        } else {
          radarMap.removeLayer(radarSatGroup);
          radarStreetLayer.addTo(radarMap);
          radarCurrentLayer = "street";
        }
        document.querySelectorAll("[data-radar-layer]").forEach((b) => {
          b.classList.toggle("active", b.getAttribute("data-radar-layer") === layerType);
        });
      });
    });

    const recenterBtn = document.getElementById("radar-recenter-btn");
    if (recenterBtn) {
      recenterBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (radarMap) {
          if (currentRider && currentRider.last_lat && currentRider.last_lng) {
            radarMap.flyTo([currentRider.last_lat, currentRider.last_lng], 14, { duration: 1.0 });
          } else {
            radarMap.flyTo([9.2000, 124.7200], 11, { duration: 1.0 });
          }
        }
      });
    }
  }

  if (toggleRadarMapBtn && radarMapContainer) {
    toggleRadarMapBtn.addEventListener("click", () => {
      const isHidden = radarMapContainer.classList.contains("hidden");
      if (isHidden) {
        radarMapContainer.classList.remove("hidden");
        toggleRadarMapBtn.textContent = "✕ Close Map";
        initRadarMap();
        setTimeout(() => {
          if (radarMap) radarMap.invalidateSize();
        }, 150);
      } else {
        radarMapContainer.classList.add("hidden");
        toggleRadarMapBtn.textContent = "🗺️ Radar Map";
      }
    });
  }

  if (coRidersList && coRidersList.dataset.callDelegated !== "1") {
    coRidersList.dataset.callDelegated = "1";
    coRidersList.addEventListener("click", (e) => {
      const callBtn = e.target.closest(".co-rider-free-call-btn");
      if (!callBtn) return;
      const targetId = parseInt(callBtn.getAttribute("data-rider-id") || "0", 10);
      const targetName = callBtn.getAttribute("data-rider-name") || "Fellow Rider";
      const targetPhone = callBtn.getAttribute("data-rider-phone") || "";
      const targetTown = callBtn.getAttribute("data-rider-town") || "Camiguin";
      if (!targetId) return;
      if (window.CCRCVoiceCall && typeof window.CCRCVoiceCall.startRiderCall === "function") {
        window.CCRCVoiceCall.startRiderCall(targetId, targetName, targetPhone, targetTown);
      } else {
        alert("In-App Voice Call module is loading. Please try again.");
      }
    });
  }

  function resolveCoRiderStatusUI(r) {
    const ts = String(r.trip_status || "").toLowerCase();
    const ws = String(r.work_status || "").toLowerCase();

    if (ts === "in_progress" || ws === "heading_destination") {
      return {
        key: "in_progress",
        avatarClass: "is-heading",
        badgeClass: "badge-heading",
        badgeText: "🚀 In Transit",
        detailClass: "status-heading",
        detailText: "On trip heading to destination (Busy)",
        pinBg: "#ea580c",
        pinEmoji: "🚀",
        isAvailable: false,
      };
    }

    if (ts === "accepted" || ws === "accepting_booking" || Boolean(r.has_active_job)) {
      return {
        key: "accepted",
        avatarClass: "is-accepting",
        badgeClass: "badge-accepting",
        badgeText: "🛵 Accepted Booking",
        detailClass: "status-accepting",
        detailText: "Accepted a trip — heading to pickup (Busy)",
        pinBg: "#d97706",
        pinEmoji: "🛵",
        isAvailable: false,
      };
    }

    if (ts === "completed" || ws === "completed") {
      const doneTime = r.last_completed_at ? String(r.last_completed_at).slice(11, 16) : "";
      const timeSuffix = doneTime ? ` (${doneTime})` : "";
      return {
        key: "completed",
        avatarClass: "is-available",
        badgeClass: "badge-completed",
        badgeText: "✓ Completed • Available",
        detailClass: "status-completed",
        detailText: `Trip completed${timeSuffix} — Available na karon!`,
        pinBg: "#16a34a",
        pinEmoji: "✅",
        isAvailable: true,
      };
    }

    return {
      key: "available",
      avatarClass: "is-available",
      badgeClass: "badge-completed",
      badgeText: "🟢 Available",
      detailClass: "status-available",
      detailText: "Free & ready for booking",
      pinBg: "#16a34a",
      pinEmoji: "🟢",
      isAvailable: true,
    };
  }

  async function fetchCoRiders() {
    if (!currentRider) return;
    try {
      const res = await fetch(`/api/rider/co-riders${riderQuerySuffix()}`);
      if (!res.ok) return;
      const data = await res.json();
      const list = data.co_riders || [];

      if (coRidersCountPill) {
        coRidersCountPill.textContent = `${list.length} Online`;
      }

      const summaryEl = document.getElementById("co-riders-status-summary");
      if (summaryEl) {
        if (list.length === 0) {
          summaryEl.classList.add("hidden");
        } else {
          let availCnt = 0;
          let compCnt = 0;
          let accCnt = 0;
          let transitCnt = 0;
          list.forEach((r) => {
            const st = resolveCoRiderStatusUI(r);
            if (st.key === "in_progress") transitCnt++;
            else if (st.key === "accepted") accCnt++;
            else if (st.key === "completed") {
              compCnt++;
              availCnt++;
            } else {
              availCnt++;
            }
          });
          summaryEl.innerHTML = `
            <span class="badge" style="background:#dcfce7;color:#15803d;border:1px solid #86efac;font-size:0.72rem;padding:3px 8px;">🟢 ${availCnt} Available${compCnt > 0 ? ` (${compCnt} Completed)` : ""}</span>
            <span class="badge" style="background:#fef3c7;color:#b45309;border:1px solid #fde68a;font-size:0.72rem;padding:3px 8px;">🛵 ${accCnt} Accepted Booking</span>
            <span class="badge" style="background:#ffedd5;color:#c2410c;border:1px solid #fed7aa;font-size:0.72rem;padding:3px 8px;">🚀 ${transitCnt} In Transit</span>
          `;
          summaryEl.classList.remove("hidden");
        }
      }

      if (!coRidersList) return;

      if (list.length === 0) {
        coRidersList.innerHTML = `
          <div class="empty-state" style="padding:1rem;">
            <span class="text-muted">You are the only online rider right now. Waiting for fellow riders!</span>
          </div>
        `;
        return;
      }

      coRidersList.innerHTML = list.map((r) => {
        const isSelf = Boolean(r.is_self);
        const st = resolveCoRiderStatusUI(r);
        const avatarHtml = r.avatar_url
          ? `<img src="${escapeHtml(r.avatar_url)}" alt="${escapeHtml(r.name)}" class="co-rider-avatar ${st.avatarClass}">`
          : `<div class="co-rider-avatar-placeholder ${st.avatarClass}">🛵</div>`;

        const selfBadge = isSelf ? `<span class="badge badge-accent" style="font-size:0.7rem;padding:2px 7px;">You</span>` : '';
        const statusBadge = `<span class="badge ${st.badgeClass}" style="font-size:0.7rem;padding:2px 8px;">${st.badgeText}</span>`;
        const town = escapeHtml(r.municipality || 'Camiguin');

        const actionBtns = (!isSelf)
          ? `
            <button type="button"
                    class="btn btn-sm btn-inapp-call co-rider-free-call-btn"
                    data-rider-id="${escapeHtml(String(r.id))}"
                    data-rider-name="${escapeHtml(r.name || 'Fellow Rider')}"
                    data-rider-phone="${escapeHtml(r.phone || '')}"
                    data-rider-town="${town}"
                    style="font-size:0.75rem;padding:6px 11px;border-radius:8px;white-space:nowrap;">
              🔊 Free In-App Call
            </button>
            ${r.phone ? `<a href="sms:${escapeHtml(r.phone)}" class="btn btn-sm btn-outline" style="font-size:0.74rem;padding:5px 9px;border-radius:8px;text-decoration:none;" title="Send SMS">💬 SMS</a>` : ''}
          `
          : '';

        return `
          <div class="co-rider-item ${isSelf ? 'is-self' : ''}">
            ${avatarHtml}
            <div class="co-rider-info">
              <div class="co-rider-name-row">
                <span class="co-rider-name">${escapeHtml(r.name)}</span>
                ${selfBadge}
                ${statusBadge}
              </div>
              <div class="co-rider-status-detail ${st.detailClass}">
                ${escapeHtml(st.detailText)}
              </div>
              <div class="co-rider-sub">
                🏍️ ${escapeHtml(r.bike_model)} &bull; Plate: <strong>${escapeHtml(r.plate_number)}</strong>
              </div>
              <div class="co-rider-footer-row">
                <span class="co-rider-town">📍 ${town}</span>
                ${actionBtns ? `<div class="co-rider-actions">${actionBtns}</div>` : ''}
              </div>
            </div>
          </div>
        `;
      }).join("");

      if (radarMap) {
        const activeIds = new Set();
        list.forEach((r) => {
          if (r.last_lat && r.last_lng) {
            activeIds.add(r.id);
            const isSelf = Boolean(r.is_self);
            const st = resolveCoRiderStatusUI(r);
            const iconHtml = isSelf
              ? `<div style="background:#f97316;color:#fff;width:34px;height:34px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:16px;border:2px solid #fff;box-shadow:0 2px 8px rgba(0,0,0,0.4);">🛵</div>`
              : `<div style="background:${st.pinBg};color:#fff;width:30px;height:30px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:14px;border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,0.3);">${st.pinEmoji}</div>`;

            const customIcon = L.divIcon({
              className: "co-rider-radar-pin",
              html: iconHtml,
              iconSize: [34, 34],
              iconAnchor: [17, 17],
            });

            const popupHtml = `<strong>${escapeHtml(r.name)}</strong><br><span style="font-weight:700;">${st.badgeText}</span><br>${escapeHtml(r.bike_model)} (${escapeHtml(r.plate_number)})<br>📍 ${escapeHtml(r.municipality || 'Camiguin')}`;

            if (!radarMarkers[r.id]) {
              radarMarkers[r.id] = L.marker([r.last_lat, r.last_lng], { icon: customIcon })
                .addTo(radarMap)
                .bindPopup(popupHtml);
            } else {
              radarMarkers[r.id].setIcon(customIcon);
              radarMarkers[r.id].setLatLng([r.last_lat, r.last_lng]);
              radarMarkers[r.id].setPopupContent(popupHtml);
            }
          }
        });

        Object.keys(radarMarkers).forEach((id) => {
          if (!activeIds.has(parseInt(id, 10))) {
            radarMap.removeLayer(radarMarkers[id]);
            delete radarMarkers[id];
          }
        });
      }
    } catch (_) {}
  }


  // ---------------------------------------------------------------------------
  // Rider Ratings & Customer Feedback Loader
  // ---------------------------------------------------------------------------
  // Show only the latest few reviews; "View all" expands the list (scrolls inside its own box)
  const REVIEWS_PREVIEW_COUNT = 3;
  let riderReviewsExpanded = false;

  const RIDER_COMPLIMENT_LABELS = {
    polite: "😊 Polite & Respectful",
    safe_driver: "🛵 Safe Driver",
    fast_pickup: "⚡ Fast Pickup",
    clean_bike: "✨ Clean Bike",
    great_care: "🎁 Careful Handling",
  };

  async function loadRiderReviews() {
    if (!currentRider) return;
    try {
      const res = await fetch(`/api/reviews/${currentRider.id}?limit=100`);
      if (!res.ok) return;
      const data = await res.json();
      const reviews = data.reviews || [];
      const complimentBadges = Array.isArray(data.compliment_badges) ? data.compliment_badges : [];
      const catalogMap = Object.assign({}, RIDER_COMPLIMENT_LABELS, data.catalog || {});
      // total / average come from the server, so they stay correct even with hundreds of reviews
      const totalReviews = Number.isFinite(Number(data.total)) ? Number(data.total) : reviews.length;

      let avgRating = Number(currentRider.rating_avg || 5.0);
      if (typeof data.average === "number") {
        avgRating = data.average;
      } else if (reviews.length > 0) {
        const sum = reviews.reduce((acc, r) => acc + Number(r.rating || 5), 0);
        avgRating = sum / reviews.length;
      }
      const avgFormatted = avgRating.toFixed(1);

      const headerVal = document.getElementById("dash-rider-rating-val");
      const headerCnt = document.getElementById("dash-rider-reviews-count");
      const cardPill = document.getElementById("rider-card-avg-pill");
      if (headerVal) headerVal.textContent = avgFormatted;
      if (headerCnt) headerCnt.textContent = `(${totalReviews} review${totalReviews === 1 ? "" : "s"})`;
      if (cardPill) cardPill.textContent = `★ ${avgFormatted}`;

      // Render Rider Motivational Compliment Badges Wall
      const wallWrap = document.getElementById("rider-compliment-wall");
      const wallList = document.getElementById("rider-compliment-badges-list");
      if (wallWrap && wallList) {
        if (complimentBadges.length > 0) {
          wallList.innerHTML = complimentBadges.map((b) => `
            <span class="rh-compliment-pill">
              <span>${escapeHtml(b.label || catalogMap[b.key] || b.key)}</span>
              <strong class="rh-compliment-pill-cnt">&times;${Number(b.count || 1)}</strong>
            </span>
          `).join("");
          wallWrap.classList.remove("hidden");
        } else {
          wallList.innerHTML = "";
          wallWrap.classList.add("hidden");
        }
      }

      const listEl = document.getElementById("rider-reviews-list");
      if (!listEl) return;

      if (!reviews.length) {
        listEl.innerHTML = `
          <div class="empty-state rh-reviews-empty">
            <span class="text-muted">No passenger ratings yet. Star ratings and feedback will appear here after completed trips!</span>
          </div>
        `;
        return;
      }

      const toggleBtn = document.getElementById("rider-reviews-toggle");
      const shownReviews = riderReviewsExpanded ? reviews : reviews.slice(0, REVIEWS_PREVIEW_COUNT);
      listEl.style.maxHeight = riderReviewsExpanded ? "70vh" : "";
      listEl.style.overflowY = riderReviewsExpanded ? "auto" : "";
      if (toggleBtn) {
        if (totalReviews > REVIEWS_PREVIEW_COUNT) {
          toggleBtn.classList.remove("hidden");
          toggleBtn.textContent = riderReviewsExpanded
            ? `▲ Show latest ${REVIEWS_PREVIEW_COUNT}`
            : `▼ View all (${totalReviews} reviews)`;
        } else {
          toggleBtn.classList.add("hidden");
        }
      }

      listEl.innerHTML = shownReviews.map((rv) => {
        const ratingNum = Math.max(1, Math.min(5, Number(rv.rating || 5)));
        const starsHtml = "★".repeat(ratingNum) + '<span style="color:#cbd5e1;">' + "★".repeat(5 - ratingNum) + "</span>";
        const dateStr = rv.created_at ? rv.created_at.slice(0, 16).replace("T", " ") : "";
        const rvTags = Array.isArray(rv.compliment_tags) ? rv.compliment_tags : [];
        const tagsHtml = rvTags.length
          ? `<div class="rh-review-tags-row">${rvTags.map((k) => `<span class="rh-review-tag-chip">${escapeHtml(catalogMap[k] || k)}</span>`).join("")}</div>`
          : "";
        const commentHtml = rv.comment
          ? `<div style="margin-top:8px;font-size:0.84rem;color:#334155;background:#f8fafc;padding:8px 11px;border-radius:9px;border-left:3px solid #f59e0b;line-height:1.4;">&ldquo;${escapeHtml(rv.comment)}&rdquo;</div>`
          : (!rvTags.length ? `<div style="margin-top:4px;font-size:0.76rem;color:#94a3b8;font-style:italic;">No written comment</div>` : "");

        return `
          <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:12px 13px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <div>
                <strong style="color:#0f172a;font-size:0.9rem;">👤 ${escapeHtml(rv.customer_name || "Passenger")}</strong>
                <div style="font-size:0.73rem;color:#64748b;">${escapeHtml(dateStr)}</div>
              </div>
              <div style="color:#f59e0b;font-size:1.05rem;letter-spacing:1px;font-variant-numeric:tabular-nums;" title="${ratingNum} out of 5 stars">
                ${starsHtml} <strong style="font-size:0.82rem;color:#b45309;">(${ratingNum}.0)</strong>
              </div>
            </div>
            ${tagsHtml}
            ${commentHtml}
          </div>
        `;
      }).join("");
    } catch (_) {}
  }

  // =========================================================================
  // Phase 3: Rider GCash & Maya QR Pay Setup Controller
  // =========================================================================
  const openWalletBtn = document.getElementById("open-rider-wallet-btn");
  const walletModal = document.getElementById("rider-wallet-modal");
  const closeWalletBtn = document.getElementById("close-rider-wallet-btn");
  const saveWalletBtn = document.getElementById("save-rider-wallet-btn");
  const walletFeedback = document.getElementById("rider-wallet-feedback");

  const gcashNumIn = document.getElementById("rider-gcash-number-input");
  const gcashFileIn = document.getElementById("rider-gcash-qr-file");
  const gcashPrevWrap = document.getElementById("rider-gcash-qr-preview-wrap");
  const gcashPrevImg = document.getElementById("rider-gcash-qr-preview");
  const gcashClearBtn = document.getElementById("rider-gcash-qr-clear-btn");
  const gcashStatusEl = document.getElementById("rider-gcash-status");
  const gcashBtnLbl = document.getElementById("rider-gcash-qr-btn-lbl");

  const mayaNumIn = document.getElementById("rider-maya-number-input");
  const mayaFileIn = document.getElementById("rider-maya-qr-file");
  const mayaPrevWrap = document.getElementById("rider-maya-qr-preview-wrap");
  const mayaPrevImg = document.getElementById("rider-maya-qr-preview");
  const mayaClearBtn = document.getElementById("rider-maya-qr-clear-btn");
  const mayaStatusEl = document.getElementById("rider-maya-status");
  const mayaBtnLbl = document.getElementById("rider-maya-qr-btn-lbl");

  let pendingGcashQrDataUrl = "";
  let pendingMayaQrDataUrl = "";
  let clearGcashQrFlag = false;
  let clearMayaQrFlag = false;

  function _renderWalletModalState(w) {
    const gNum = (w && w.gcash_number) || "";
    const gQr = (w && w.gcash_qr_url) || "";
    const mNum = (w && w.maya_number) || "";
    const mQr = (w && w.maya_qr_url) || "";
    if (gcashNumIn) gcashNumIn.value = gNum;
    if (mayaNumIn) mayaNumIn.value = mNum;

    if (gQr) {
      if (gcashPrevImg) gcashPrevImg.src = gQr;
      if (gcashPrevWrap) gcashPrevWrap.classList.remove("hidden");
      if (gcashBtnLbl) gcashBtnLbl.textContent = "Replace GCash QR Image";
    } else {
      if (gcashPrevImg) gcashPrevImg.src = "";
      if (gcashPrevWrap) gcashPrevWrap.classList.add("hidden");
      if (gcashBtnLbl) gcashBtnLbl.textContent = "Upload GCash QR Image";
    }
    if (gcashStatusEl) {
      gcashStatusEl.textContent = (gQr && gNum) ? "✓ QR & Number Active" : (gQr ? "✓ QR Active" : (gNum ? "✓ Number Set" : "Not set"));
      gcashStatusEl.classList.toggle("is-active", Boolean(gQr || gNum));
    }

    if (mQr) {
      if (mayaPrevImg) mayaPrevImg.src = mQr;
      if (mayaPrevWrap) mayaPrevWrap.classList.remove("hidden");
      if (mayaBtnLbl) mayaBtnLbl.textContent = "Replace Maya QR Image";
    } else {
      if (mayaPrevImg) mayaPrevImg.src = "";
      if (mayaPrevWrap) mayaPrevWrap.classList.add("hidden");
      if (mayaBtnLbl) mayaBtnLbl.textContent = "Upload Maya QR Image";
    }
    if (mayaStatusEl) {
      mayaStatusEl.textContent = (mQr && mNum) ? "✓ QR & Number Active" : (mQr ? "✓ QR Active" : (mNum ? "✓ Number Set" : "Not set"));
      mayaStatusEl.classList.toggle("is-active", Boolean(mQr || mNum));
    }
  }

  async function openRiderWalletModal() {
    if (!walletModal) return;
    pendingGcashQrDataUrl = "";
    pendingMayaQrDataUrl = "";
    clearGcashQrFlag = false;
    clearMayaQrFlag = false;
    if (walletFeedback) walletFeedback.classList.add("hidden");
    walletModal.classList.remove("hidden");
    try {
      const res = await fetch("/api/rider/wallet");
      if (res.ok) {
        const data = await res.json();
        if (data && data.wallet) _renderWalletModalState(data.wallet);
      }
    } catch (_) {}
  }

  if (openWalletBtn) openWalletBtn.addEventListener("click", openRiderWalletModal);
  if (closeWalletBtn && walletModal) closeWalletBtn.addEventListener("click", () => walletModal.classList.add("hidden"));

  if (gcashFileIn) {
    gcashFileIn.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      try {
        pendingGcashQrDataUrl = await resizeImageToDataUrl(file, 900, 900, 0.88);
        clearGcashQrFlag = false;
        if (gcashPrevImg) gcashPrevImg.src = pendingGcashQrDataUrl;
        if (gcashPrevWrap) gcashPrevWrap.classList.remove("hidden");
        if (gcashBtnLbl) gcashBtnLbl.textContent = "Change GCash QR Image";
      } catch (err) {
        alert("Could not read GCash QR image: " + err.message);
      } finally {
        gcashFileIn.value = "";
      }
    });
  }
  if (gcashClearBtn) {
    gcashClearBtn.addEventListener("click", () => {
      pendingGcashQrDataUrl = "";
      clearGcashQrFlag = true;
      if (gcashPrevImg) gcashPrevImg.src = "";
      if (gcashPrevWrap) gcashPrevWrap.classList.add("hidden");
      if (gcashBtnLbl) gcashBtnLbl.textContent = "Upload GCash QR Image";
    });
  }

  if (mayaFileIn) {
    mayaFileIn.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      try {
        pendingMayaQrDataUrl = await resizeImageToDataUrl(file, 900, 900, 0.88);
        clearMayaQrFlag = false;
        if (mayaPrevImg) mayaPrevImg.src = pendingMayaQrDataUrl;
        if (mayaPrevWrap) mayaPrevWrap.classList.remove("hidden");
        if (mayaBtnLbl) mayaBtnLbl.textContent = "Change Maya QR Image";
      } catch (err) {
        alert("Could not read Maya QR image: " + err.message);
      } finally {
        mayaFileIn.value = "";
      }
    });
  }
  if (mayaClearBtn) {
    mayaClearBtn.addEventListener("click", () => {
      pendingMayaQrDataUrl = "";
      clearMayaQrFlag = true;
      if (mayaPrevImg) mayaPrevImg.src = "";
      if (mayaPrevWrap) mayaPrevWrap.classList.add("hidden");
      if (mayaBtnLbl) mayaBtnLbl.textContent = "Upload Maya QR Image";
    });
  }

  if (saveWalletBtn) {
    saveWalletBtn.addEventListener("click", async () => {
      saveWalletBtn.disabled = true;
      const origTxt = saveWalletBtn.textContent;
      saveWalletBtn.textContent = "⏳ Saving E-Wallet QR...";
      try {
        const payload = {
          gcash_number: gcashNumIn ? gcashNumIn.value.trim() : "",
          maya_number: mayaNumIn ? mayaNumIn.value.trim() : "",
          clear_gcash_qr: clearGcashQrFlag,
          clear_maya_qr: clearMayaQrFlag,
        };
        if (pendingGcashQrDataUrl) payload.gcash_qr_image = pendingGcashQrDataUrl;
        if (pendingMayaQrDataUrl) payload.maya_qr_image = pendingMayaQrDataUrl;

        const res = await fetch("/api/rider/wallet", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || "Could not save wallet profile.");
        pendingGcashQrDataUrl = "";
        pendingMayaQrDataUrl = "";
        clearGcashQrFlag = false;
        clearMayaQrFlag = false;
        if (data.wallet) _renderWalletModalState(data.wallet);
        if (walletFeedback) {
          walletFeedback.className = "rh-wallet-feedback is-ok";
          walletFeedback.textContent = "✅ GCash & Maya QR details saved! Passengers can now scan to pay you directly.";
          walletFeedback.classList.remove("hidden");
        }
      } catch (err) {
        if (walletFeedback) {
          walletFeedback.className = "rh-wallet-feedback is-err";
          walletFeedback.textContent = "⚠️ " + (err.message || "Error saving E-Wallet profile.");
          walletFeedback.classList.remove("hidden");
        }
      } finally {
        saveWalletBtn.disabled = false;
        saveWalletBtn.textContent = origTxt;
      }
    });
  }

  const reviewsToggleBtn = document.getElementById("rider-reviews-toggle");
  if (reviewsToggleBtn) {
    reviewsToggleBtn.addEventListener("click", () => {
      riderReviewsExpanded = !riderReviewsExpanded;
      loadRiderReviews();
      if (!riderReviewsExpanded) {
        const card = document.getElementById("rider-reviews-card");
        if (card) card.scrollIntoView({ block: "start" });
      }
    });
  }

  const refreshReviewsBtn = document.getElementById("refresh-reviews-btn");
  if (refreshReviewsBtn) {
    refreshReviewsBtn.addEventListener("click", loadRiderReviews);
  }

  window.addEventListener("DOMContentLoaded", () => {
    const saved = getStoredRider();
    if (saved) {
      initRiderSession(saved);
    } else {
      document.querySelectorAll(".rider-logged-only, #bottom-nav-rider-logout, #header-rider-logout-btn").forEach((el) => {
        el.classList.add("hidden");
        el.style.setProperty("display", "none", "important");
      });
      document.querySelectorAll(".rider-unlogged-only, #bottom-nav-rider-back-home, #header-rider-back-home-btn").forEach((el) => {
        el.classList.remove("hidden");
        el.style.display = "";
      });
    }
  });
})();
