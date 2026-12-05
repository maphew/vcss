Network Working Group                                         M. Desmarais
Request for Comments: 0002                                      March 2027
Category: Experimental
Updates: RFC-0001

          ATProto Syndication and Ownership Binding for repo.json
        Projecting Static Repository Descriptors onto the Atmosphere


Abstract

   This document specifies how a static RFC-0001 repo.json descriptor
   participates in the AT Protocol (ATProto) network without running an
   ATProto Personal Data Server (PDS) or daemon on the repository host.
   It defines bidirectional DID ownership verification, Lexicon record
   schemas for repository and release announcements, and a push-on-event
   publishing model compatible with Jetstream indexers and Bluesky.

1. Architecture and Non-Goals

   RFC-0001 keeps the code repository sovereign for all writes and
   serves metadata statically over HTTPS.  ATProto syndication extends
   reach without violating that boundary:

   - repo.json remains the canonical descriptor on the repository host.
   - The maintainer's existing ATProto PDS holds signed projection
     records created via com.atproto.repo.putRecord.
   - Indexers subscribe to the ATProto firehose (or Jetstream) instead
     of polling static URL lists, enabling global discovery.
   - Issues, pull requests, and permissions stay at authority_url.

2. Bidirectional Ownership Proof

   A repository claims ATProto identity via maintainer.did (and
   optionally also_known_as containing an "at://<did>/..." URI) in its
   HTTPS repo.json document.

   The maintainer proves control of that DID by publishing a signed
   io.github.maphew.vcss.repo record in their PDS repository whose
   authorityUrl and feedUrl reference the same host serving repo.json.

   An indexer verifies ownership when:

   1. The ATProto record is stored under DID D and declares feedUrl F
      and authorityUrl A on the same HTTPS host.
   2. Fetching F over HTTPS yields a valid RFC-0001 repo.json whose
      authority_url matches A and whose maintainer.did equals D.

3. Lexicon Schemas (Interim NSIDs)

   Interim Lexicon definitions live under lexicons/io/github/maphew/vcss/
   using the reverse-DNS authority of this repository's GitHub Pages
   domain (maphew.github.io):

   - io.github.maphew.vcss.repo
     Record key (rkey): repository "name" slug (e.g. "vcss").
     Mirrors core RFC-0001 fields (name, vcs, authorityUrl, feedUrl,
     cloneUrls, displayName, description, license, tags, mirrors,
     latestRelease, alsoKnownAs, updatedAt).

   - io.github.maphew.vcss.release
     Record key (rkey): TID or sanitized "<name>-<tag>" identifier.
     Immutable release announcement pointing to repoUri, name, vcs,
     tag, date, authorityUrl, and optional artifact.

4. Publishing Flow

   On commit, tag, or CI release:

   1. Generate and validate repo.json (RFC-0001).
   2. Upsert io.github.maphew.vcss.repo via com.atproto.repo.putRecord.
   3. When latest_release is present, optionally upsert
      io.github.maphew.vcss.release.
   4. Optionally publish a human-readable app.bsky.feed.post linking to
      authority_url so followers see releases in standard clients.

   Bridging to ActivityPub: because records are anchored to a DID,
   opting the maintainer or project DID into Bridgy Fed projects
   announcements into the Fediverse without running an ActivityPub
   server on the repository host.
