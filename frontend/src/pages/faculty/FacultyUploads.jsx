import {
  AlertCircle,
  CheckCircle2,
  FileAudio,
  FileText,
  Languages,
  UploadCloud,
  X,
  Loader2,
  Mic,
  RotateCcw,
} from "lucide-react";

import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { apiClient } from "../../api/client";
import { subjects as mockSubjects } from "../../data/subjects";

export const LANGUAGE_OPTIONS = [
  { label: "Kannada", value: "kan" },
  { label: "English", value: "eng" },
  { label: "Mixed", value: "mix" },
];

export const MAX_FILE_SIZE = 45 * 1024 * 1024; // 45 MB, consistent with backend MAX_UPLOAD_SIZE_BYTES
export const ALLOWED_EXTENSIONS = [".mp3", ".wav", ".m4a"];

export const RECORDING_TIPS = [
  { title: "Microphone", text: "Prefer a clear microphone or lapel/headset mic close to the speaker." },
  { title: "Format & Bitrate", text: "Maximum 45 MB. For best results, record mono audio at approximately 64 kbps." },
  { title: "Environment", text: "Record in a quiet room or lecture hall to minimize echo and reverb." },
  { title: "Noise", text: "Avoid unnecessary background chatter, keyboard clicks, or fan hum." },
  { title: "Integrity", text: "Prefer one complete lecture recording without mid-lecture cuts or splits." },
];

function FacultyUploads() {
  const navigate = useNavigate();
  const fileInputRef = useRef(null);

  /* =====================================================
     FORM STATE
  ===================================================== */

  const [lectureTitle, setLectureTitle] = useState("");
  const [subjectBatch, setSubjectBatch] = useState("");
  const [languageMix, setLanguageMix] = useState("");
  const [selectedFile, setSelectedFile] = useState(null);
  const [error, setError] = useState("");
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [subjectBatchOptions, setSubjectBatchOptions] = useState([]);

  /* =====================================================
     LOAD ACADEMIC SUBJECTS + BATCHES FROM BACKEND
  ===================================================== */

  useEffect(() => {
    let isMounted = true;

    async function loadAcademicData() {
      try {
        const fetchedSubjects = await apiClient.get("/subjects");

        if (!Array.isArray(fetchedSubjects) || fetchedSubjects.length === 0) {
          if (isMounted) {
            setSubjectBatchOptions([]);
          }
          return;
        }

        const options = [];
        for (const sub of fetchedSubjects) {
          try {
            const batches = await apiClient.get(`/subjects/${sub.id}/batches`);
            if (Array.isArray(batches) && batches.length > 0) {
              for (const b of batches) {
                options.push({
                  subjectId: sub.id,
                  batchId: b.id,
                  subjectName: sub.name,
                  subjectCode: `SUB-${sub.id}`,
                  batch: b.batchname,
                });
              }
            }
          } catch (err) {
            // Ignore batch fetch error
          }
        }

        if (isMounted) {
          setSubjectBatchOptions(options);
        }
      } catch (err) {
        if (isMounted) {
          setSubjectBatchOptions([]);
        }
      }
    }

    loadAcademicData();

    return () => {
      isMounted = false;
    };
  }, []);

  /* =====================================================
     LANGUAGE OPTIONS
  ===================================================== */

  const languageOptions = LANGUAGE_OPTIONS;

  /* =====================================================
     FILE VALIDATION
  ===================================================== */


  const allowedExtensions = ALLOWED_EXTENSIONS;

  const validateFile = (file) => {
    if (!file) {
      return false;
    }

    const lowerName = file.name.toLowerCase();

    const validExtension = allowedExtensions.some((extension) =>
      lowerName.endsWith(extension),
    );

    if (!validExtension) {
      setError(
        "Unsupported audio format. Please select an .mp3, .wav, or .m4a file.",
      );
      return false;
    }

    if (file.size === 0) {
      setError("The selected audio file is empty (0 bytes). Please select a valid recording.");
      return false;
    }

    if (file.size > MAX_FILE_SIZE) {
      setError("The selected file exceeds the maximum size of 45 MB. For best results, record mono audio at approximately 64 kbps.");
      return false;
    }

    setError("");
    return true;
  };

  /* =====================================================
     FILE SELECTION
  ===================================================== */

  const handleFileChange = (event) => {
    const file = event.target.files?.[0];

    if (!file) {
      return;
    }

    if (!validateFile(file)) {
      setSelectedFile(null);

      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }

      return;
    }

    setSelectedFile(file);
  };

  /* =====================================================
     DRAG AND DROP
  ===================================================== */

  const handleDragOver = (event) => {
    event.preventDefault();
  };

  const handleDrop = (event) => {
    event.preventDefault();

    const file = event.dataTransfer.files?.[0];

    if (!file) {
      return;
    }

    if (!validateFile(file)) {
      setSelectedFile(null);
      return;
    }

    setSelectedFile(file);
  };

  /* =====================================================
     REMOVE FILE
  ===================================================== */

  const removeFile = () => {
    setSelectedFile(null);
    setError("");

    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  /* =====================================================
     FILE SIZE FORMATTER
  ===================================================== */

  const formatFileSize = (bytes) => {
    if (!bytes) {
      return "0 MB";
    }

    const sizeInMB = bytes / (1024 * 1024);

    if (sizeInMB >= 1) {
      return `${sizeInMB.toFixed(2)} MB`;
    }

    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  };

  /* =====================================================
     FORM VALIDATION
  ===================================================== */

  const isFormComplete =
    lectureTitle.trim() &&
    subjectBatch &&
    languageMix &&
    selectedFile &&
    !isUploading;

  /* =====================================================
     CLEAR FORM
  ===================================================== */

  const clearForm = () => {
    setLectureTitle("");
    setSubjectBatch("");
    setLanguageMix("");
    setSelectedFile(null);
    setError("");

    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  /* =====================================================
     CANCEL
  ===================================================== */

  const handleCancel = () => {
    const hasEnteredData =
      lectureTitle.trim() || subjectBatch || languageMix || selectedFile;

    if (hasEnteredData) {
      clearForm();
      return;
    }

    navigate("/faculty/dashboard");
  };

  /* =====================================================
     REAL BACKEND UPLOAD
  ===================================================== */

  const handleStartTranscription = async (event) => {
    event.preventDefault();

    setError("");

    if (!lectureTitle.trim()) {
      setError("Please enter the lecture title.");
      return;
    }

    if (!subjectBatch) {
      setError("Please select a subject and batch.");
      return;
    }

    if (!languageMix) {
      setError("Please select the primary language mix.");
      return;
    }

    if (!selectedFile) {
      setError("Please select a lecture audio file.");
      return;
    }

    if (!validateFile(selectedFile)) {
      return;
    }

    const parts = subjectBatch.split("|");
    const selectedBatchId = parseInt(parts[1], 10) || 1;

    setIsUploading(true);
    setUploadProgress(0);

    try {
      const formData = new FormData();
      formData.append("title", lectureTitle.trim());
      formData.append("batch_id", selectedBatchId);
      formData.append("file", selectedFile);

      let createdLecture;
      if (typeof apiClient.upload === "function") {
        createdLecture = await apiClient.upload(
          "/lectures/upload",
          formData,
          (pct) => setUploadProgress(pct),
        );
      } else {
        createdLecture = await apiClient.post("/lectures/upload", formData);
      }

      setIsUploading(false);
      setUploadProgress(100);
      clearForm();
      navigate(`/faculty/lectures/${createdLecture.id}`);
    } catch (err) {
      setIsUploading(false);
      const message =
        err?.message ||
        err?.detail ||
        "Upload failed. Please verify the file format and try again.";
      setError(message);
    }
  };

  /* =====================================================
     SELECTED SUBJECT INFORMATION
  ===================================================== */

  const selectedSubjectBatch = subjectBatchOptions.find(
    (item) => `${item.subjectId}|${item.batch}` === subjectBatch,
  );

  return (
    <div className="page">
      {/* =====================================================
          PAGE HEADER
      ===================================================== */}

      <section>
        <p className="eyebrow">LECTURE PROCESSING</p>

        <h1
          style={{
            marginBottom: 8,
          }}
        >
          Upload Lecture
        </h1>

        <p
          className="muted"
          style={{
            margin: 0,
            maxWidth: 700,
            lineHeight: 1.65,
          }}
        >
          Upload a lecture recording to begin transcription and generate
          learning resources for faculty review.
        </p>
      </section>

      {/* =====================================================
          FORM
      ===================================================== */}

      <form
        className="card"
        onSubmit={handleStartTranscription}
        style={{
          marginTop: 24,
          padding: 26,
          maxWidth: 920,
        }}
      >
        {/* =================================================
            ERROR
        ================================================= */}

        {error && (
          <div
            role="alert"
            style={{
              display: "flex",
              alignItems: "flex-start",
              gap: 10,
              padding: 13,
              marginBottom: 22,
              borderRadius: 9,
              border: "1px solid #f4c7c7",
              background: "#fff4f4",
              color: "#a12626",
              fontSize: 13,
              lineHeight: 1.5,
            }}
          >
            <AlertCircle
              size={18}
              style={{
                flexShrink: 0,
                marginTop: 1,
              }}
            />

            <span>{error}</span>
          </div>
        )}

        {/* =================================================
            LECTURE TITLE
        ================================================= */}

        <div className="upload-form-field">
          <label
            htmlFor="faculty-upload-title"
            style={{
              display: "flex",
              alignItems: "center",
              gap: 7,
              fontWeight: 600,
            }}
          >
            <FileText size={16} />
            Lecture Title
          </label>

          <input
            id="faculty-upload-title"
            type="text"
            value={lectureTitle}
            onChange={(event) => {
              setLectureTitle(event.target.value);
              setError("");
            }}
            placeholder="Enter lecture title"
            disabled={isUploading}
          />
        </div>

        {/* =================================================
            SUBJECT + LANGUAGE
        ================================================= */}

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(2, minmax(0, 1fr))",
            gap: 18,
            marginTop: 20,
          }}
        >
          {/* Subject + Batch */}

          <div className="upload-form-field">
            <label htmlFor="faculty-subject-batch">Subject and Batch</label>

            <select
              id="faculty-subject-batch"
              value={subjectBatch}
              onChange={(event) => {
                setSubjectBatch(event.target.value);
                setError("");
              }}
              disabled={isUploading || subjectBatchOptions.length === 0}
            >
              {subjectBatchOptions.length === 0 ? (
                <option value="">No subjects/batches available on backend</option>
              ) : (
                <option value="">Select subject and batch</option>
              )}

              {subjectBatchOptions.map((item) => (
                <option
                  key={`${item.subjectId}-${item.batchId || item.batch}`}
                  value={`${item.subjectId}|${item.batchId || 1}|${item.batch}`}
                >
                  {item.subjectName}
                  {item.subjectCode ? ` (${item.subjectCode})` : ""}
                  {" — "}
                  {item.batch}
                </option>
              ))}
            </select>

            {subjectBatchOptions.length === 0 && (
              <p style={{ margin: "6px 0 0", fontSize: 12, color: "#667085" }}>
                No active subjects/batches found for your account on the backend.
              </p>
            )}
          </div>

          {/* Language */}

          <div className="upload-form-field">
            <label
              htmlFor="faculty-language-mix"
              style={{
                display: "flex",
                alignItems: "center",
                gap: 7,
              }}
            >
              <Languages size={16} />
              Primary Language Mix
            </label>

            <select
              id="faculty-language-mix"
              value={languageMix}
              onChange={(event) => {
                setLanguageMix(event.target.value);
                setError("");
              }}
              disabled={isUploading}
            >
              <option value="">Select language mix</option>

              {languageOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* =================================================
            SELECTED SUBJECT INFORMATION
        ================================================= */}

        {selectedSubjectBatch && (
          <div
            style={{
              marginTop: 14,
              padding: "10px 12px",
              borderRadius: 8,
              background: "#f7f9fc",
              color: "#607087",
              fontSize: 12,
            }}
          >
            Selected:{" "}
            <strong>
              {selectedSubjectBatch.subjectName} — {selectedSubjectBatch.batch}
            </strong>
          </div>
        )}

        {/* =================================================
            AUDIO FILE
        ================================================= */}

        <div
          className="upload-form-field"
          style={{
            marginTop: 24,
          }}
        >
          <label
            style={{
              display: "flex",
              alignItems: "center",
              gap: 7,
              marginBottom: 10,
            }}
          >
            <FileAudio size={16} />
            Lecture Audio
          </label>

          {!selectedFile ? (
            <div
              className="upload-drop-zone"
              onDrop={handleDrop}
              onDragOver={handleDragOver}
              onClick={() => {
                if (!isUploading) {
                  fileInputRef.current?.click();
                }
              }}
              role="button"
              tabIndex={0}
              onKeyDown={(event) => {
                if (
                  !isUploading &&
                  (event.key === "Enter" || event.key === " ")
                ) {
                  event.preventDefault();

                  fileInputRef.current?.click();
                }
              }}
              style={{
                cursor: isUploading ? "not-allowed" : "pointer",
                padding: "38px 22px",
                textAlign: "center",
              }}
            >
              <div
                style={{
                  width: 52,
                  height: 52,
                  margin: "0 auto",
                  borderRadius: "50%",
                  background: "#eaf2ff",
                  color: "#1769aa",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                <UploadCloud size={26} />
              </div>

              <h3
                style={{
                  marginTop: 15,
                  marginBottom: 6,
                }}
              >
                Drag and drop your lecture audio
              </h3>

              <p
                className="muted"
                style={{
                  margin: 0,
                  fontSize: 13,
                }}
              >
                or click to browse from your device
              </p>

              <p
                className="muted"
                style={{
                  marginTop: 12,
                  marginBottom: 0,
                  fontSize: 12,
                }}
              >
                Supported formats: .mp3, .wav, .m4a
              </p>

              <p
                className="muted"
                style={{
                  marginTop: 4,
                  marginBottom: 0,
                  fontSize: 12,
                }}
              >
                Maximum 45 MB. For best results, record mono audio at approximately 64 kbps.
              </p>

              <input
                ref={fileInputRef}
                type="file"
                accept=".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/x-m4a,audio/mp4"
                onChange={handleFileChange}
                disabled={isUploading}
                style={{
                  display: "none",
                }}
              />
            </div>
          ) : (
            <div
              style={{
                border: "1px solid #e1e7ef",
                borderRadius: 10,
                padding: 16,
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 16,
                background: "#ffffff",
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 12,
                  minWidth: 0,
                }}
              >
                <div
                  style={{
                    width: 42,
                    height: 42,
                    borderRadius: 9,
                    background: "#eaf2ff",
                    color: "#1769aa",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    flexShrink: 0,
                  }}
                >
                  <FileAudio size={21} />
                </div>

                <div
                  style={{
                    minWidth: 0,
                  }}
                >
                  <strong
                    style={{
                      display: "block",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {selectedFile.name}
                  </strong>

                  <span
                    className="muted"
                    style={{
                      display: "block",
                      marginTop: 3,
                      fontSize: 12,
                    }}
                  >
                    {formatFileSize(selectedFile.size)}
                  </span>
                </div>
              </div>

              <button
                type="button"
                onClick={removeFile}
                disabled={isUploading}
                aria-label="Remove selected file"
                title="Remove selected file"
                style={{
                  width: 34,
                  height: 34,
                  border: "1px solid #e2e8f0",
                  borderRadius: 8,
                  background: "#ffffff",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  cursor: isUploading ? "not-allowed" : "pointer",
                  flexShrink: 0,
                }}
              >
                <X size={17} />
              </button>
            </div>
          )}
        </div>

        {/* =================================================
            RECORDING TIPS FOR LECTURERS
        ================================================= */}

        <div
          style={{
            marginTop: 22,
            padding: "16px 18px",
            borderRadius: 10,
            background: "#f8fafc",
            border: "1px solid #e2e8f0",
          }}
        >
          <div style={{ display: "flex", alignItems: "flex-start", gap: 11 }}>
            <Mic size={19} style={{ color: "#1769aa", flexShrink: 0, marginTop: 1 }} />
            <div>
              <strong style={{ fontSize: 13, color: "#1e293b" }}>
                Recording Tips for High-Accuracy AI Transcription:
              </strong>
              <ul style={{ margin: "8px 0 0", paddingLeft: 18, fontSize: 12, color: "#475569", lineHeight: 1.6 }}>
                <li><strong>Microphone:</strong> Prefer a clear microphone or lapel/headset mic positioned close to the speaker.</li>
                <li><strong>Environment:</strong> Record in a quiet room or lecture hall to minimize echo and reverb.</li>
                <li><strong>Noise:</strong> Avoid unnecessary background chatter, keyboard clicks, or fan hum.</li>
                <li><strong>Integrity:</strong> Prefer one complete lecture recording without mid-lecture cuts or splits.</li>
              </ul>
            </div>
          </div>
        </div>

        {/* =================================================
            UPLOAD PROGRESS BAR
        ================================================= */}

        {isUploading && (
          <div
            style={{
              marginTop: 20,
              padding: "16px 18px",
              borderRadius: 10,
              background: "#f0f7ff",
              border: "1px solid #c7dffc",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
              <span style={{ fontSize: 13, fontWeight: 600, color: "#1769aa" }}>
                {uploadProgress < 100 ? "Uploading lecture audio..." : "Finalizing upload on server..."}
              </span>
              <span style={{ fontSize: 13, fontWeight: 700, color: "#1769aa" }}>
                {uploadProgress}%
              </span>
            </div>
            <div style={{ width: "100%", height: 8, background: "#d7e6f8", borderRadius: 4, overflow: "hidden" }}>
              <div
                style={{
                  width: `${Math.max(uploadProgress, 5)}%`,
                  height: "100%",
                  background: "#1769aa",
                  transition: "width 0.25s ease",
                }}
              />
            </div>
          </div>
        )}

        {/* =================================================
            PROCESSING INFORMATION
        ================================================= */}

        <div
          style={{
            marginTop: 24,
            padding: 16,
            borderRadius: 10,
            background: "#f5f9ff",
            border: "1px solid #d7e6f8",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "flex-start",
              gap: 11,
            }}
          >
            <CheckCircle2
              size={19}
              style={{
                color: "#1769aa",
                flexShrink: 0,
                marginTop: 1,
              }}
            />

            <div>
              <strong
                style={{
                  fontSize: 13,
                }}
              >
                What happens after transcription starts?
              </strong>

              <p
                className="muted"
                style={{
                  margin: "6px 0 0",
                  fontSize: 12,
                  lineHeight: 1.65,
                }}
              >
                LectAI will process the recording and prepare the transcript and
                generated learning resources. The content will not be
                automatically published to students. Faculty must review and
                edit the generated transcript and learning materials before
                publishing or re-publishing the lecture.
              </p>
            </div>
          </div>
        </div>

        {/* =================================================
            ACTIONS
        ================================================= */}

        <div
          style={{
            marginTop: 26,
            paddingTop: 20,
            borderTop: "1px solid #e7ebf0",
            display: "flex",
            justifyContent: "flex-end",
            alignItems: "center",
            gap: 10,
            flexWrap: "wrap",
          }}
        >
          <button
            type="button"
            className="secondary-action-button"
            onClick={handleCancel}
            disabled={isUploading}
          >
            Cancel
          </button>

          <button
            type="submit"
            className="primary-action-button"
            disabled={!isFormComplete || isUploading}
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              gap: 8,
              opacity: isFormComplete && !isUploading ? 1 : 0.55,
              cursor: isFormComplete && !isUploading ? "pointer" : "not-allowed",
            }}
          >
            {isUploading ? (
              <>
                <Loader2 size={17} className="animate-spin" />
                <span>
                  {uploadProgress > 0 && uploadProgress < 100
                    ? `Uploading (${uploadProgress}%)...`
                    : "Uploading..."}
                </span>
              </>
            ) : error && selectedFile ? (
              <>
                <RotateCcw size={17} />
                <span>Retry Upload</span>
              </>
            ) : (
              <>
                <UploadCloud size={17} />
                <span>Upload Lecture</span>
              </>
            )}
          </button>
        </div>
      </form>
    </div>
  );
}

export default FacultyUploads;
