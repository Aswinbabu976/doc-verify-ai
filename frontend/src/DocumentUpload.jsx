import { useEffect, useRef, useState } from "react";

export default function DocumentUpload({ applications = [] }) {
  const [applicationId, setApplicationId] = useState("");
  const [file, setFile] = useState(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const formRef = useRef(null);

  useEffect(() => {
    if (
      !applications.some((application) => application.id === applicationId)
    ) {
      setApplicationId(applications[0]?.id || "");
    }
  }, [applications, applicationId]);

  async function handleUpload(event) {
    event.preventDefault();
    setMessage("");
    setError("");

    if (!applicationId) {
      setError("Select an application before uploading.");
      return;
    }

    if (!file) {
      setError("Choose a PDF file first.");
      return;
    }

    if (file.size > 10 * 1024 * 1024) {
      setError("The file must be 10 MB or smaller.");
      return;
    }

    const token = localStorage.getItem("access_token");
    if (!token) {
      setError("Please sign in again before uploading.");
      return;
    }

    const formData = new FormData();
    formData.append("application_id", applicationId);
    formData.append("file", file);

    try {
      const apiUrl = import.meta.env.VITE_API_URL || "http://localhost:8000";
      const response = await fetch(`${apiUrl}/documents`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
      });

      const data = await response.json();

      if (!response.ok) {
        setError(data.detail || "Upload failed.");
        return;
      }

      setMessage(`Uploaded ${data.filename} successfully.`);
      setFile(null);
      formRef.current?.reset();
    } catch {
      setError("Could not reach the backend. Check that Docker is running.");
    }
  }

  return (
    <section style={{ marginTop: "16px" }}>
      <h3>Upload a document</h3>

      <form ref={formRef} onSubmit={handleUpload}>
        <label htmlFor="application-select">Application</label>
        <select
          id="application-select"
          value={applicationId}
          onChange={(event) => setApplicationId(event.target.value)}
          required
          disabled={applications.length === 0}
        >
          {applications.length === 0 ? (
            <option value="">Create an application first</option>
          ) : (
            applications.map((application) => (
              <option key={application.id} value={application.id}>
                {`Application created ${new Date(
                  application.created_at
                ).toLocaleString()} — ${application.status}`}
              </option>
            ))
          )}
        </select>

        <label htmlFor="document-file">PDF file (maximum 10 MB)</label>
        <input
          id="document-file"
          type="file"
          accept=".pdf,application/pdf"
          onChange={(event) => setFile(event.target.files[0] || null)}
          required
        />

        <button type="submit" disabled={applications.length === 0}>
          Upload PDF
        </button>
      </form>

      {message && <p className="message">{message}</p>}
      {error && <p className="error">{error}</p>}
    </section>
  );
}
