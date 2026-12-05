Network Working Group                                         M. Desmarais
Request for Comments: 0001                                      March 2027
Category: Standards Track
ISSN: 0000-0000

              The repo.json Metadata Specification
         A Lightweight Code Repository Syndication Format


Abstract

   This document defines repo.json, a minimal JSON document format for
   syndicating code repository metadata and clone locations across
   independent networks.  Modeled after the simplicity of RSS 2.0,
   repo.json enables decentralized project discovery, multi-endpoint
   mirror declaration, and release tracking for distributed version
   control systems (including Fossil and Git) without requiring runtime
   server daemons or cross-forge state synchronization.

1. Introduction

   Modern source code collaboration suffers from platform lock-in.
   Independent operators of minimalist version control systems, such as
   Fossil SCM and self-hosted Git daemons, face an obscurity penalty
   due to the absence of a standardized, crawler-friendly discovery
   protocol.

   Existing federation standards (e.g., ForgeFed, ActivityPub) mandate
   complex state synchronization across issue trackers, pull requests,
   and permission sets.  Conversely, repo.json intentionally restricts
   its scope to announcement and discovery:

   - The repository authority remains sovereign for all writes.
   - Syndication follows a static "pull" architecture over HTTPS.
   - Registries, indexers, and local readers ingest descriptors as
     unprivileged clients.

2. Document Discovery and Transport

   A repo.json document MUST be encoded using UTF-8 [RFC3629] and served
   with the media type "application/json".

   Publishers SHOULD host the descriptor at the well-known relative URI:

      /.well-known/repo.json

   When embedded within a native Fossil SCM repository using unversioned
   file storage, the descriptor SHOULD be served under:

      /uv/repo.json

   Aggregators and web clients MAY discover the feed via an HTML <link>
   element placed in the repository's root web UI:

      <link rel="repository" type="application/json" href="/uv/repo.json">

3. Document Structure

   A repo.json file consists of a single root JSON object containing
   top-level metadata fields, an array of clone endpoints, optional
   mirror declarations, and an optional release object.

3.1. Required Fields

   - version (string): MUST be "1.0".
   - name (string): ^[a-z0-9_-]+$, max length 64.
   - vcs (string): Lowercase identifier for the VCS (SCM-agnostic).
   - authority_url (string): Canonical HTTPS URL for human access and
     writes.
   - clone_urls (array of objects): Non-empty array of {protocol, url}
     endpoints.

3.2. Optional Fields

   - display_name (string, max 128)
   - description (string, max 512)
   - tags (array of strings, each max 32, unique)
   - license (string, SPDX identifier)
   - maintainer (object: {name (required), email?, did?})
   - mirrors (array of objects, max 16: {url, type: "exact"|"export",
     sync_status_url?})
   - latest_release (object: {tag (required), date (RFC 3339, required),
     artifact?})
   - also_known_as (array of unique URI strings, max 16; e.g.
     "at://did:plc:...", "https://mastodon.social/@user")

4. Parser and Processing Rules

   - Unknown Field Tolerance: Parsers MUST ignore unrecognized keys.
   - Unknown VCS Handling: Unrecognized VCS types MUST NOT cause fatal
     errors.
   - Scheme and Transport Restrictions: authority_url MUST use https://.
   - Hash/Revision Handling: Sanitize release artifact/revision tokens.
   - Size and Mirror Limits: Enforce <= 1 MiB document size and <= 16
     mirrors.
