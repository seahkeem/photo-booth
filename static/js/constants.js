export const PHOTO_WIDTH = 576;
export const PHOTO_HEIGHT = 288;

export const CAPTURE_ERRORS = Object.freeze({
  CAMERA_PERMISSION_DENIED:
    'Camera access is blocked. Allow the camera in your site settings, then select RETRY CAMERA.',
  CAMERA_NOT_FOUND: 'No camera was found. Please ask a staff member for help.',
  CAMERA_UNAVAILABLE: 'The camera could not start. Close any app using it and try again.',
  CAMERA_INSECURE_CONTEXT: 'Please ask a staff member to open the secure booth link.',
  CAMERA_UNSUPPORTED: 'Please open the booth in a browser that supports camera access.',
  CAMERA_DISCONNECTED: 'The camera disconnected. Reconnect it and retake both photos.',
  RECORDING_UNSUPPORTED:
    'This browser cannot record the session. Please ask a staff member for help.',
  RECORDING_FAILED: 'The video could not be recorded. Please try again.',
  CAPTURE_FAILED: 'The photos could not be captured. Please try again.',
});

export const BACKUP_ERRORS = Object.freeze({
  SD_CARD_MISSING: 'Please ask a staff member to insert the booth SD card.',
  BACKUP_UNAVAILABLE: 'Please ask a staff member to check the backup folder.',
  BACKUP_STORAGE_FULL: 'The backup drive is full. Please ask a staff member for help.',
  BACKUP_NOT_WRITABLE:
    'The booth cannot save to the backup drive. Please ask a staff member for help.',
  SESSION_INCOMPLETE: 'Part of the session is missing. Please retake both photos.',
  INVALID_PHOTO: 'The photo could not be read. Please retake both photos.',
  UPLOAD_TOO_LARGE: 'This session is too large to save. Please ask a staff member for help.',
  RECEIPT_BUILD_FAILED:
    'The print image could not be prepared. Please ask a staff member for help.',
  BACKUP_FAILED: 'The session could not be saved. Please try again.',
});

export const PRINT_ERRORS = Object.freeze({
  INVALID_PRINT_REQUEST:
    'The print request could not be accepted. Please ask a staff member for help.',
  COPY_COUNT_CONFLICT:
    'This order already has a different copy count. Please ask a staff member for help.',
  RECEIPT_UNAVAILABLE:
    'The print file is unavailable. Please ask a staff member to check the backup drive.',
  QUEUE_UNAVAILABLE: 'The print queue is unavailable. Please ask a staff member for help.',
  PRINTER_NOT_FOUND: 'Check that the printer is on and the USB cable is connected.',
  PRINTER_QUEUE_UNAVAILABLE: 'Check the printer queue on the booth computer.',
  PRINT_TRANSFER_UNCERTAIN: 'Check the paper and cover, then see whether this copy printed.',
  JOB_STATE_CHANGED: 'This copy’s status has changed. Check the print queue again.',
});

export const CONNECTION_ERRORS = Object.freeze({
  SERVER_UNREACHABLE: 'Could not reach the booth server. Please try again.',
  INVALID_SERVER_RESPONSE: 'The booth server returned an unexpected response. Please try again.',
  ORDER_RECOVERY_FAILED: 'Please ask a staff member to check the print queue before trying again.',
});
