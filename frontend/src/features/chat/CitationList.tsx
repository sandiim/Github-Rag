import type { Citation } from "../../types/api";

export function citationAccessibleName(citation: Citation, index: number) {
  return `Citation ${index + 1}: ${citation.path}, lines ${citation.startLine} to ${citation.endLine}`;
}

export function CitationLabel({ citation, index }: { citation: Citation; index: number }) {
  const fileName = citation.path.split(/[\\/]/).pop() || citation.path;

  return <>
    <span className="citation-index">[{index + 1}]</span>
    <span className="citation-path">{fileName}</span>
    <span className="citation-range">L{citation.startLine}-{citation.endLine}</span>
  </>;
}

export function CitationList({ citations }: { citations: Citation[] }) { 
  if (!citations || citations.length === 0) return null;
  
  return (
    <ul className="citations">
      {citations.map((citation, index) => (
        <li key={citation.url}>
          <a 
            href={citation.url} 
            target="_blank" 
            rel="noreferrer" 
            className="citation-item"
            aria-label={citationAccessibleName(citation, index)}
            title={citation.path}
          >
            <CitationLabel citation={citation} index={index} />
          </a>
        </li>
      ))}
    </ul>
  ); 
}
