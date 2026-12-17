import React, { useEffect, useState } from 'react';
import { getExtensionSettings, saveExtensionSettings } from '../shared/api';
import { DEFAULT_BACKEND_URL } from '../shared/types';

export const Options: React.FC = () => {
  const [backendUrl, setBackendUrl] = useState(DEFAULT_BACKEND_URL);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);

  useEffect(() => {
    void getExtensionSettings().then((res) => {
      if (res.ok && res.data) {
        setBackendUrl(res.data.backendUrl);
      }
    });
  }, []);

  const handleSave = async (event: React.FormEvent) => {
    event.preventDefault();
    setSavedMessage(null);
    const res = await saveExtensionSettings(backendUrl);
    if (res.ok && res.data) {
      setBackendUrl(res.data.backendUrl);
      setSavedMessage('Settings saved.');
    } else {
      setSavedMessage(res.error ?? 'Failed to save settings.');
    }
  };

  return (
    <div style={{ maxWidth: 480, margin: '32px auto', fontFamily: 'system-ui, sans-serif' }}>
      <h1 style={{ fontSize: 20, marginBottom: 12 }}>QuillPilot Settings</h1>
      <form onSubmit={(e) => void handleSave(e)}>
        <label style={{ display: 'block', fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
          Backend API Base URL
        </label>
        <input
          type="url"
          value={backendUrl}
          onChange={(e) => setBackendUrl(e.target.value)}
          placeholder={DEFAULT_BACKEND_URL}
          style={{
            width: '100%',
            padding: '8px 10px',
            borderRadius: 6,
            border: '1px solid #dadce0',
            fontSize: 13,
            marginBottom: 12,
            boxSizing: 'border-box',
          }}
        />
        <button
          type="submit"
          style={{
            padding: '8px 16px',
            borderRadius: 6,
            border: 'none',
            background: '#1a73e8',
            color: '#fff',
            cursor: 'pointer',
            fontSize: 13,
          }}
        >
          Save
        </button>
      </form>
      {savedMessage && (
        <p style={{ marginTop: 12, fontSize: 13, color: '#137333' }}>{savedMessage}</p>
      )}
    </div>
  );
};
