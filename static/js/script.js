import {
  PHOTO_WIDTH,
  PHOTO_HEIGHT,
  CAPTURE_ERRORS,
  BACKUP_ERRORS,
  PRINT_ERRORS,
  CONNECTION_ERRORS,
} from './constants.js';

const cameraScreen = document.getElementById('camera-screen');
const previewScreen = document.getElementById('preview-screen');
const camera = document.getElementById('camera');
const cameraFrame = camera.closest('.camera-frame');
const firstShot = document.getElementById('first-shot');

const captureButton = document.getElementById('capture-btn');
const retakeButton = document.getElementById('retake-btn');
const printButton = document.getElementById('print-btn');

const copiesOutput = document.getElementById('print-copies');
const copyUp = document.getElementById('copy-up');
const copyDown = document.getElementById('copy-down');

const resultCanvas = document.getElementById('result-canvas');
const resultPlaceholder = document.getElementById('result-placeholder');
const resultDate = document.getElementById('result-date');
const ctx = resultCanvas.getContext('2d');

const countdownOverlay = document.getElementById('countdown-overlay');
const countdownNumber = document.getElementById('countdown-number');

const modal = document.getElementById('error-modal');
const modalMessage = document.getElementById('modal-message');
const closeButton = document.getElementById('modal-close-btn');

const items = document.getElementById('queue-items');
let previousStatus = '';

const pendingKey = 'pos80.pending-registration';

let photos = [];
let originalPhotos = [];
let isCapturing = false;
let session = null;

let mediaRecorder = null;
let recordingChunks = [];
let recordingBlob = null;
let recordingError = null;

function wait(ms) {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

const watchedRetries = new Map();
let retryButton = null;
let printedButton = null;

function clearModalActions() {
  if (retryButton !== null) {
    retryButton.remove();
  }
  if (printedButton !== null) {
    printedButton.remove();
  }
  retryButton = null;
  printedButton = null;
  closeButton.textContent = 'OK';
}

function showErrorModal(message) {
  clearModalActions();
  modalMessage.textContent = message;
  modal.hidden = false;
  closeButton.focus();
}

function formatOrderTime(value) {
  if (!value) {
    return 'Date unavailable';
  }

  const [date, time] = value.split('T');
  const [year, month, day] = date.split('-');
  const months = [
    'Jan',
    'Feb',
    'Mar',
    'Apr',
    'May',
    'Jun',
    'Jul',
    'Aug',
    'Sep',
    'Oct',
    'Nov',
    'Dec',
  ];

  return `${Number(day)} ${months[Number(month) - 1]}, ${year} ${time}`;
}

function getBatchProgress(batch) {
  let total = 1;
  if (Number.isSafeInteger(batch.total)) {
    total = batch.total;
  }
  let sentCount = 0;
  if (Number.isSafeInteger(batch.sent_count)) {
    sentCount = batch.sent_count;
  }
  let { state } = batch;
  if (!state) {
    state = 'queued';
    if (sentCount >= total) {
      state = 'sent';
    }
  }
  return { total, sentCount, state };
}

function getModalJob(batch, blockedJob, jobs) {
  if (blockedJob && blockedJob.session === batch.session) {
    return blockedJob;
  }
  if (Number.isSafeInteger(batch.job_id) && Number.isSafeInteger(batch.revision)) {
    return {
      id: batch.job_id,
      revision: batch.revision,
      code: batch.code || '',
      state: batch.state,
    };
  }
  if (Array.isArray(jobs)) {
    return jobs.find((job) => job.session === batch.session) || null;
  }
  return null;
}

function openBatchModal(batch, blockedJob, statusJobs) {
  clearModalActions();
  const targetJob = getModalJob(batch, blockedJob, statusJobs);
  const { state } = getBatchProgress(batch);

  modalMessage.textContent = formatOrderTime(batch.ordered_at);

  if (state === 'sent' && targetJob) {
    retryButton = document.createElement('button');
    retryButton.type = 'button';
    retryButton.className = 'modal-button';
    retryButton.textContent = 'Print';

    retryButton.addEventListener('click', async () => {
      retryButton.disabled = true;
      closeButton.disabled = true;

      try {
        await api(`/print/jobs/${targetJob.id}/retry`, {
          revision: targetJob.revision,
        });

        watchedRetries.set(batch.session, new Map([[targetJob.id, targetJob.revision]]));

        previousStatus = '';
        clearModalActions();
        modal.hidden = true;
      } catch (error) {
        showErrorModal(error.message);
      } finally {
        closeButton.disabled = false;
      }
    });

    closeButton.textContent = 'Cancel';
    closeButton.before(retryButton);
  }

  if (state !== 'sent') {
    retryButton = document.createElement('button');
    retryButton.type = 'button';
    retryButton.className = 'modal-button';
    retryButton.textContent = 'Print';

    printedButton = document.createElement('button');
    printedButton.type = 'button';
    printedButton.className = 'modal-button';
    printedButton.textContent = 'Mark Done';

    const submitAction = async (path) => {
      retryButton.disabled = true;
      printedButton.disabled = true;
      closeButton.disabled = true;

      try {
        await api(path, {});
        previousStatus = '';
        clearModalActions();
        modal.hidden = true;
        return true;
      } catch (error) {
        showErrorModal(error.message);
        return false;
      } finally {
        closeButton.disabled = false;
      }
    };

    retryButton.addEventListener('click', async () => {
      const revisions = new Map(
        statusJobs
          .filter((job) => job.session === batch.session)
          .map((job) => [job.id, job.revision]),
      );

      const accepted = await submitAction(`/print/sessions/${batch.session}/retry`);

      if (accepted) {
        watchedRetries.set(batch.session, revisions);
      }
    });

    printedButton.addEventListener('click', () => {
      submitAction(`/print/sessions/${batch.session}/received`);
    });

    closeButton.textContent = 'Cancel';
    closeButton.before(retryButton, printedButton);
  }

  modal.hidden = false;
  (retryButton || closeButton).focus();
}

closeButton.addEventListener('click', () => {
  clearModalActions();
  modal.hidden = true;
});

function showCaptureError(code, error) {
  console.error(`[${code}]`, error);
  showErrorModal(CAPTURE_ERRORS[code]);
}

function connectionError(code, cause) {
  const error = new Error(CONNECTION_ERRORS[code], { cause });
  error.code = code;
  return error;
}

function setCopies(value) {
  copiesOutput.value = String(Math.max(1, value));
  copyDown.disabled = Number(copiesOutput.value) <= 1;
}

copyUp.addEventListener('click', () => {
  setCopies(Number(copiesOutput.value) + 1);
});

copyDown.addEventListener('click', () => {
  setCopies(Number(copiesOutput.value) - 1);
});

function showCameraView() {
  cameraScreen.style.display = 'block';
  previewScreen.style.display = 'none';

  if (camera.srcObject) {
    camera.style.display = 'block';
    camera.play().catch(console.error);
  }

  window.scrollTo({ top: 0, behavior: 'instant' });
}

function showPreviewView() {
  cameraScreen.style.display = 'none';
  previewScreen.style.display = 'block';
  window.scrollTo({ top: 0, behavior: 'instant' });
}

async function startCamera() {
  captureButton.disabled = true;

  try {
    if (!window.isSecureContext) {
      throw new Error('CAMERA_INSECURE_CONTEXT');
    }

    const { mediaDevices } = navigator;
    if (!mediaDevices || typeof mediaDevices.getUserMedia !== 'function') {
      throw new Error('CAMERA_UNSUPPORTED');
    }

    const stream = await mediaDevices.getUserMedia({
      video: {
        facingMode: 'user',
        width: { ideal: 1920 },
        height: { ideal: 1080 },
      },
      audio: false,
    });

    camera.srcObject = stream;
    await camera.play();

    camera.style.display = 'block';
    captureButton.textContent = 'TAKE PHOTO';
  } catch (error) {
    if (camera.srcObject !== null) {
      camera.srcObject.getTracks().forEach((track) => track.stop());
    }
    camera.srcObject = null;

    let code = 'CAMERA_UNAVAILABLE';

    if (Object.hasOwn(CAPTURE_ERRORS, error.message)) {
      code = error.message;
    } else if (error.name === 'NotAllowedError') {
      code = 'CAMERA_PERMISSION_DENIED';
    } else if (error.name === 'NotFoundError') {
      code = 'CAMERA_NOT_FOUND';
    }

    captureButton.textContent = 'RETRY CAMERA';
    showCaptureError(code, error);
  } finally {
    captureButton.disabled = false;
  }
}

function drawCroppedImage(source, targetCtx, width, height) {
  const sourceWidth = source.videoWidth || source.width;
  const sourceHeight = source.videoHeight || source.height;
  const targetRatio = width / height;

  const cropWidth = Math.min(sourceWidth, sourceHeight * targetRatio);
  const cropHeight = Math.min(sourceHeight, sourceWidth / targetRatio);
  const cropX = (sourceWidth - cropWidth) / 2;
  const cropY = (sourceHeight - cropHeight) / 2;

  targetCtx.drawImage(source, cropX, cropY, cropWidth, cropHeight, 0, 0, width, height);
}

function getCameraTrack() {
  if (camera.srcObject === null) {
    return null;
  }
  const [track] = camera.srcObject.getVideoTracks();
  return track;
}

function takePhoto() {
  const track = getCameraTrack();

  if (!track || track.readyState === 'ended') {
    throw new Error('CAMERA_DISCONNECTED');
  }

  if (camera.readyState < 2 || !camera.videoWidth || !camera.videoHeight) {
    throw new Error('CAMERA_UNAVAILABLE');
  }

  if (photos.length >= 2) {
    return;
  }

  const originalCanvas = document.createElement('canvas');
  originalCanvas.width = camera.videoWidth;
  originalCanvas.height = camera.videoHeight;
  originalCanvas.getContext('2d').drawImage(camera, 0, 0);

  const photoCanvas = document.createElement('canvas');
  photoCanvas.width = PHOTO_WIDTH;
  photoCanvas.height = PHOTO_HEIGHT;

  const photoCtx = photoCanvas.getContext('2d');
  photoCtx.translate(PHOTO_WIDTH, 0);
  photoCtx.scale(-1, 1);

  drawCroppedImage(originalCanvas, photoCtx, PHOTO_WIDTH, PHOTO_HEIGHT);

  originalPhotos.push(originalCanvas);
  photos.push(photoCanvas);
}

function startRecording() {
  if (!camera.srcObject) {
    throw new Error('CAMERA_DISCONNECTED');
  }

  if (!window.MediaRecorder) {
    throw new Error('RECORDING_UNSUPPORTED');
  }

  recordingChunks = [];
  recordingBlob = null;
  recordingError = null;
  mediaRecorder = null;

  const mimeTypes = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm', 'video/mp4'];

  const mimeType = mimeTypes.find((type) => MediaRecorder.isTypeSupported(type));

  if (!mimeType) {
    throw new Error('RECORDING_UNSUPPORTED');
  }

  try {
    mediaRecorder = new MediaRecorder(camera.srcObject, { mimeType });

    mediaRecorder.ondataavailable = (event) => {
      if (event.data.size > 0) {
        recordingChunks.push(event.data);
      }
    };

    mediaRecorder.onerror = (event) => {
      recordingError = event.error || new Error('RECORDING_FAILED');
    };

    mediaRecorder.start(1000);
  } catch (cause) {
    throw new Error('RECORDING_FAILED', { cause });
  }
}

async function stopRecording() {
  const recorder = mediaRecorder;
  if (!recorder || recorder.state === 'inactive') {
    return;
  }

  await new Promise((resolve, reject) => {
    recorder.addEventListener('stop', resolve, { once: true });

    try {
      recorder.stop();
    } catch (cause) {
      reject(new Error('RECORDING_FAILED', { cause }));
    }
  });

  recordingBlob = new Blob(recordingChunks, { type: recorder.mimeType });
}

async function runCountdown() {
  countdownOverlay.style.display = 'flex';

  try {
    for (let number = 2; number >= 1; number -= 1) {
      countdownNumber.textContent = String(number);
      // eslint-disable-next-line no-await-in-loop -- Display each countdown tick in sequence.
      await wait(1000);
    }

    takePhoto();
  } finally {
    countdownOverlay.style.display = 'none';
  }
}

function composePhotos() {
  session = { id: crypto.randomUUID(), backedUp: false, copies: null };

  setCopies(1);
  copyUp.disabled = false;
  printButton.textContent = 'PRINT';

  const today = new Date();
  const day = String(today.getDate()).padStart(2, '0');
  const month = String(today.getMonth() + 1).padStart(2, '0');
  resultDate.textContent = `${day}-${month}-${today.getFullYear()}`;

  resultCanvas.width = PHOTO_WIDTH;
  resultCanvas.height = PHOTO_HEIGHT * 2;

  ctx.drawImage(photos[0], 0, 0, PHOTO_WIDTH, PHOTO_HEIGHT);
  ctx.drawImage(photos[1], 0, PHOTO_HEIGHT, PHOTO_WIDTH, PHOTO_HEIGHT);

  resultCanvas.style.display = 'block';
  resultPlaceholder.style.display = 'none';

  captureButton.textContent = 'COMPLETED';
  captureButton.disabled = true;
  retakeButton.disabled = false;
  printButton.disabled = false;
}

function retakePhotos() {
  if (isCapturing) {
    return;
  }

  firstShot.hidden = true;
  cameraFrame.classList.remove('is-second');
  countdownOverlay.style.display = 'none';

  session = null;
  photos = [];
  originalPhotos = [];
  recordingBlob = null;
  recordingChunks = [];

  ctx.clearRect(0, 0, resultCanvas.width, resultCanvas.height);
  resultCanvas.style.display = 'none';
  resultPlaceholder.style.display = 'flex';

  captureButton.textContent = 'TAKE PHOTO';
  captureButton.disabled = false;
  retakeButton.disabled = true;
  printButton.disabled = true;

  showCameraView();
}

async function startCaptureSequence() {
  if (isCapturing || photos.length !== 0) {
    return;
  }

  if (!camera.srcObject || camera.readyState < 2) {
    showCaptureError('CAMERA_UNAVAILABLE', new Error('Camera is not ready.'));
    return;
  }

  isCapturing = true;
  captureButton.disabled = true;
  retakeButton.disabled = true;
  printButton.disabled = true;

  try {
    startRecording();
    await runCountdown();

    firstShot.getContext('2d').drawImage(photos[0], 0, 0);
    firstShot.hidden = false;
    cameraFrame.classList.add('is-second');

    await wait(700);
    await runCountdown();
    await stopRecording();

    if (recordingError || recordingBlob === null || recordingBlob.size === 0) {
      throw new Error('RECORDING_FAILED', { cause: recordingError });
    }

    composePhotos();
    showPreviewView();
  } catch (error) {
    let code = 'CAPTURE_FAILED';
    const track = getCameraTrack();

    if (!track || track.readyState === 'ended') {
      code = 'CAMERA_DISCONNECTED';
    } else if (Object.hasOwn(CAPTURE_ERRORS, error.message)) {
      code = error.message;
    }

    try {
      await stopRecording();
    } catch (stopError) {
      console.error('Could not stop recording', stopError);
    }

    isCapturing = false;
    retakePhotos();
    showCaptureError(code, error.cause || error);
  } finally {
    isCapturing = false;
  }
}

function canvasToBlob(canvas) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob !== null && blob.size > 0) {
        resolve(blob);
      } else {
        reject(new Error(BACKUP_ERRORS.SESSION_INCOMPLETE));
      }
    }, 'image/png');
  });
}

// Read the response body separately so a broken connection during download
// and an invalid JSON document produce the appropriate messages.
async function requestJson(path, options) {
  let response;
  let body;

  try {
    response = await fetch(path, options);

    // A proxy can return an HTML error page for an oversized upload.
    if (path === '/backup' && response.status === 413) {
      return {
        response,
        data: { success: false, code: 'UPLOAD_TOO_LARGE' },
      };
    }

    body = await response.text();
  } catch (cause) {
    throw connectionError('SERVER_UNREACHABLE', cause);
  }

  let data;
  try {
    data = JSON.parse(body);
  } catch (cause) {
    throw connectionError('INVALID_SERVER_RESPONSE', cause);
  }

  if (data === null || typeof data.success !== 'boolean') {
    throw connectionError('INVALID_SERVER_RESPONSE');
  }

  return { response, data };
}

async function uploadBackup() {
  if (originalPhotos.length !== 2 || recordingBlob === null || recordingBlob.size === 0) {
    throw new Error(BACKUP_ERRORS.SESSION_INCOMPLETE);
  }

  const formData = new FormData();
  formData.append('session_id', session.id);
  formData.append('photo_1', await canvasToBlob(originalPhotos[0]), 'photo_1.png');
  formData.append('photo_2', await canvasToBlob(originalPhotos[1]), 'photo_2.png');
  formData.append('combined', await canvasToBlob(resultCanvas), 'combined.png');

  let extension = 'webm';
  if (recordingBlob.type.startsWith('video/mp4')) {
    extension = 'mp4';
  }
  formData.append('recording', recordingBlob, `recording.${extension}`);

  const { response, data } = await requestJson('/backup', {
    method: 'POST',
    body: formData,
  });

  if (!response.ok || !data.success) {
    let message = BACKUP_ERRORS.BACKUP_FAILED;

    if (Object.hasOwn(BACKUP_ERRORS, data.code)) {
      message = BACKUP_ERRORS[data.code];
    } else if (typeof data.message === 'string' && data.message) {
      message = data.message;
    }

    throw new Error(message);
  }
}

async function api(path, payload) {
  const options = { cache: 'no-store' };

  if (payload !== undefined) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(payload);
  }

  const { response, data } = await requestJson(path, options);

  if (!response.ok || !data.success) {
    let message = data.message || 'Request failed.';
    if (Object.hasOwn(PRINT_ERRORS, data.code)) {
      message = PRINT_ERRORS[data.code];
    }
    throw new Error(message);
  }

  return data;
}

function pendingStorage(action) {
  try {
    return action(window.sessionStorage);
  } catch (cause) {
    throw connectionError('ORDER_RECOVERY_FAILED', cause);
  }
}

function readPendingOrder() {
  return pendingStorage((storage) => {
    const raw = storage.getItem(pendingKey);
    if (raw === null) {
      return null;
    }

    const order = JSON.parse(raw);
    const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

    if (
      order === null ||
      typeof order.id !== 'string' ||
      !uuidPattern.test(order.id) ||
      !Number.isSafeInteger(order.copies) ||
      order.copies < 1
    ) {
      throw new Error('Invalid stored print order.');
    }

    return order;
  });
}

async function registerCopies(order) {
  for (let copy = 1; copy <= order.copies; copy += 1) {
    // eslint-disable-next-line no-await-in-loop -- Register copies in print order.
    await api('/print', {
      session_id: order.id,
      copies: order.copies,
      copy,
    });
  }

  // Clear only after the server has acknowledged every copy.
  pendingStorage((storage) => storage.removeItem(pendingKey));
}

async function printPhotos() {
  if (!session || printButton.disabled) {
    return;
  }

  printButton.disabled = true;
  retakeButton.disabled = true;
  copyUp.disabled = true;
  copyDown.disabled = true;

  try {
    if (!session.backedUp) {
      await uploadBackup();
      session.backedUp = true;
    }

    if (session.copies === null) {
      const order = {
        id: session.id,
        copies: Number(copiesOutput.value),
      };

      if (!Number.isSafeInteger(order.copies) || order.copies < 1) {
        throw new Error(PRINT_ERRORS.INVALID_PRINT_REQUEST);
      }

      // Save before submitting the first copy so a reload can resume this order.
      pendingStorage((storage) => {
        storage.setItem(pendingKey, JSON.stringify(order));
      });

      session.copies = order.copies;
    }

    await registerCopies(session);
    retakeButton.disabled = false;
  } catch (error) {
    console.error('Print registration failed', error);
    showErrorModal(error.message);
    printButton.disabled = false;

    if (session.copies === null) {
      retakeButton.disabled = false;
      copyUp.disabled = false;
      setCopies(Number(copiesOutput.value));
    }
  }
}

async function monitor() {
  try {
    const status = await api('/print/queue');

    if (!Number.isSafeInteger(status.pending) || !Array.isArray(status.jobs)) {
      throw connectionError('INVALID_SERVER_RESPONSE');
    }

    // Stop after opening one modal so later failures remain pending.
    // eslint-disable-next-line no-restricted-syntax
    for (const [sessionId, revisions] of watchedRetries) {
      const failed = status.jobs.find(
        (job) =>
          job.session === sessionId &&
          job.state === 'check' &&
          revisions.has(job.id) &&
          job.revision > revisions.get(job.id),
      );

      if (failed) {
        if (modal.hidden) {
          watchedRetries.delete(sessionId);
          showErrorModal(PRINT_ERRORS[failed.code] || PRINT_ERRORS.PRINT_TRANSFER_UNCERTAIN);
          break;
        }
      } else {
        const batch = status.batches.find((item) => item.session === sessionId);
        if (!batch || batch.state === 'sent') {
          watchedRetries.delete(sessionId);
        }
      }
    }

    const signature = JSON.stringify(status);

    if (previousStatus !== signature) {
      let batches = [];
      if (Array.isArray(status.batches)) {
        batches = status.batches;
      }

      items.replaceChildren();

      if (batches.length) {
        const grid = document.createElement('div');
        grid.className = 'queue-grid';
        grid.setAttribute('role', 'group');
        grid.setAttribute('aria-label', 'Print queue and history');

        batches.forEach((batch) => {
          const { total, sentCount, state } = getBatchProgress(batch);
          const label = `Session ${batch.session.slice(0, 8)} · ${sentCount}/${total} · ${state}`;

          const cell = document.createElement('button');
          cell.type = 'button';
          cell.setAttribute('aria-label', label);
          cell.className = 'queue-cell';
          cell.dataset.state = state;
          cell.title = label;

          if (total > 1) {
            if (state === 'sent') {
              cell.textContent = String(total);
            } else {
              const completed = document.createElement('span');
              completed.className = 'completed-count';
              completed.textContent = String(sentCount);

              const requested = document.createElement('span');
              requested.className = 'total-count';
              requested.textContent = String(total);

              cell.append(completed, requested);
            }
          }

          cell.addEventListener('click', () => {
            openBatchModal(batch, status.blocked, status.jobs);
          });

          grid.append(cell);
        });

        items.append(grid);
      }

      previousStatus = signature;
    }
  } catch {
    previousStatus = '';
    items.replaceChildren();
  } finally {
    setTimeout(monitor, 2000);
  }
}

captureButton.addEventListener('click', () => {
  const track = getCameraTrack();

  if (!track || track.readyState === 'ended') {
    startCamera();
    return;
  }

  startCaptureSequence();
});

retakeButton.addEventListener('click', retakePhotos);
printButton.addEventListener('click', printPhotos);

async function initialize() {
  captureButton.disabled = true;

  try {
    const pending = readPendingOrder();

    if (pending) {
      await registerCopies(pending);
    }
  } catch (error) {
    console.error('Could not recover pending order', error);
    showErrorModal(error.message);
    return;
  }

  showCameraView();
  await startCamera();
}

monitor();
initialize();
