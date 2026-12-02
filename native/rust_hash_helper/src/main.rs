use std::collections::HashMap;
use std::io::{self, BufRead, Write};
use std::time::{Duration, Instant};

const PROTOCOL_NAME: &str = "SC_HASH_HELPER";
const PROTOCOL_VERSION: &str = "1";
const MAX_RECORDS: usize = 75_000;
const MAX_PATH_BYTES: usize = 1_048_576;
const PARTIAL_CHUNK: usize = 128 * 1024;
const FULL_CHUNK: usize = 1024 * 1024;

struct InputFile {
    size: u64,
    path: String,
}

struct DigestBucket<'a> {
    digest: [u8; 32],
    files: Vec<&'a InputFile>,
}

fn main() {
    if std::env::args().nth(1).as_deref() == Some("--version") {
        println!("SunriseCleanerHash protocol=1");
        return;
    }

    if let Err(error) = run() {
        let message = error.to_string().replace('\t', " ").replace('\r', " ").replace('\n', " ");
        let _ = writeln!(io::stdout().lock(), "ERR\t{message}");
        std::process::exit(1);
    }
}

fn run() -> io::Result<()> {
    let stdin = io::stdin();
    let mut lines = stdin.lock().lines();
    let header = lines
        .next()
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "missing protocol header"))??;
    let fields: Vec<&str> = header.split('\t').collect();
    if fields.len() != 4 || fields[0] != PROTOCOL_NAME || fields[1] != PROTOCOL_VERSION {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid protocol header"));
    }
    let max_groups: i64 = fields[2]
        .parse()
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "invalid group limit"))?;
    if max_groups < 1 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid group limit"));
    }
    let expected_count: usize = fields[3]
        .parse()
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "invalid input count"))?;
    if expected_count > MAX_RECORDS {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "input count exceeds limit"));
    }

    let mut output = io::BufWriter::new(io::stdout().lock());
    writeln!(output, "P\tinput\t0\t{}\t0", expected_count)?;
    output.flush()?;
    let mut files = Vec::with_capacity(expected_count);
    for line in lines {
        let line = line?;
        let (size_text, path_hex) = line
            .split_once('\t')
            .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "invalid input record"))?;
        let size: u64 = size_text
            .parse()
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "invalid file size"))?;
        if path_hex.len() > MAX_PATH_BYTES * 2 {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "path exceeds limit"));
        }
        let path_bytes = decode_hex(path_hex)?;
        let path = String::from_utf8(path_bytes)
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "path is not UTF-8"))?;
        if files.last().map_or(false, |previous: &InputFile| previous.size < size) {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "input sizes out of order"));
        }
        files.push(InputFile { size, path });
        if files.len() > MAX_RECORDS {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "too many input records"));
        }
        if files.len() % 256 == 0 || files.len() == expected_count {
            writeln!(output, "P\tinput\t{}\t{}\t0", files.len(), expected_count)?;
            output.flush()?;
        }
    }
    if files.len() != expected_count {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "input count mismatch"));
    }

    let total = files.len();
    writeln!(output, "P\tpartial\t0\t{total}\t0")?;
    output.flush()?;

    let mut provider = sha256::Provider::new()?;
    // One read buffer per helper invocation; only the initialized read slice is hashed.
    let mut read_buffer = vec![0u8; FULL_CHUNK];
    let mut partial_done = 0usize;
    let mut partial_reported = 0usize;
    let mut full_done = 0usize;
    let mut groups_emitted = 0usize;
    let mut truncated = false;
    let mut cursor = 0usize;
    let mut last_progress = Instant::now();

    while cursor < files.len() {
        let size = files[cursor].size;
        let end = files[cursor..]
            .iter()
            .position(|file| file.size != size)
            .map(|offset| cursor + offset)
            .unwrap_or(files.len());
        if end - cursor < 2 {
            cursor = end;
            continue;
        }

        let mut partial_buckets: Vec<DigestBucket> = Vec::new();
        let mut partial_indexes: HashMap<[u8; 32], usize> = HashMap::new();
        for file in &files[cursor..end] {
            if let Some(digest) = provider.partial(&file.path, file.size, &mut read_buffer)? {
                let index = *partial_indexes.entry(digest).or_insert_with(|| {
                    partial_buckets.push(DigestBucket { digest, files: Vec::new() });
                    partial_buckets.len() - 1
                });
                partial_buckets[index].files.push(file);
            }
            partial_done += 1;
            if last_progress.elapsed() >= Duration::from_millis(250) || partial_done == total {
                writeln!(output, "P\tpartial\t{partial_done}\t{total}\t0")?;
                partial_reported = partial_done;
                output.flush()?;
                last_progress = Instant::now();
            }
        }

        for partial_bucket in partial_buckets.iter().filter(|bucket| bucket.files.len() >= 2) {
            // Python emits groups per partial bucket, in insertion order.
            // Do not process later buckets once the group limit is reached.
            let mut full_buckets: Vec<DigestBucket> = Vec::new();
            let mut full_indexes: HashMap<[u8; 32], usize> = HashMap::new();
            for &file in &partial_bucket.files {
                let mut report = |fraction: f64| -> io::Result<()> {
                    if last_progress.elapsed() >= Duration::from_millis(250) {
                        writeln!(output, "P\tfull\t{full_done}\t{total}\t{fraction:.6}")?;
                        output.flush()?;
                        last_progress = Instant::now();
                    }
                    Ok(())
                };
                let full_digest = provider.full(&file.path, file.size, &mut read_buffer, &mut report);
                drop(report);
                if let Some(digest) = full_digest? {
                    let index = *full_indexes.entry(digest).or_insert_with(|| {
                        full_buckets.push(DigestBucket { digest, files: Vec::new() });
                        full_buckets.len() - 1
                    });
                    full_buckets[index].files.push(file);
                }
                full_done += 1;
                // Coalesce progress for small files; completed groups and END
                // still carry exact counts, and cancellation is independent of stdout.
                if last_progress.elapsed() >= Duration::from_millis(250) {
                    writeln!(output, "P\tfull\t{full_done}\t{total}\t0")?;
                    output.flush()?;
                    last_progress = Instant::now();
                }
            }
            let mut reported_group_counts = false;
            for bucket in full_buckets.iter().filter(|bucket| bucket.files.len() >= 2) {
                if !reported_group_counts {
                    // Counts precede completed group output so a cancelled
                    // consumer can retain a consistent partial result.
                    if partial_reported != partial_done {
                        writeln!(output, "P\tpartial\t{partial_done}\t{total}\t0")?;
                        partial_reported = partial_done;
                    }
                    writeln!(output, "P\tfull\t{full_done}\t{total}\t0")?;
                    reported_group_counts = true;
                }
                writeln!(
                    output,
                    "B\t{size}\t{}\t{}",
                    encode_hex(&bucket.digest),
                    bucket.files.len()
                )?;
                for file in &bucket.files {
                    writeln!(output, "M\t{}", encode_hex(file.path.as_bytes()))?;
                }
                writeln!(output, "E")?;
                output.flush()?;
                last_progress = Instant::now();
                groups_emitted += 1;
                if groups_emitted as i64 >= max_groups {
                    truncated = true;
                    break;
                }
            }
            if truncated {
                break;
            }
        }

        cursor = end;
        if truncated {
            break;
        }
    }

    writeln!(output, "END\t{partial_done}\t{full_done}\t{}", u8::from(truncated))?;
    output.flush()?;
    Ok(())
}

fn decode_hex(value: &str) -> io::Result<Vec<u8>> {
    if value.len() % 2 != 0 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "odd-length hex value"));
    }
    let mut bytes = Vec::with_capacity(value.len() / 2);
    for pair in value.as_bytes().chunks_exact(2) {
        let high = hex_nibble(pair[0])?;
        let low = hex_nibble(pair[1])?;
        bytes.push((high << 4) | low);
    }
    Ok(bytes)
}

fn hex_nibble(value: u8) -> io::Result<u8> {
    match value {
        b'0'..=b'9' => Ok(value - b'0'),
        b'a'..=b'f' => Ok(value - b'a' + 10),
        b'A'..=b'F' => Ok(value - b'A' + 10),
        _ => Err(io::Error::new(io::ErrorKind::InvalidData, "invalid hex value")),
    }
}

fn encode_hex(value: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut output = String::with_capacity(value.len() * 2);
    for byte in value {
        output.push(HEX[(byte >> 4) as usize] as char);
        output.push(HEX[(byte & 0x0f) as usize] as char);
    }
    output
}

#[cfg(windows)]
mod sha256 {
    use super::{Duration, PARTIAL_CHUNK};
    use std::ffi::c_void;
    use std::fs::{File, OpenOptions};
    use std::io::{self, Read, Seek, SeekFrom};
    use std::os::windows::io::AsRawHandle;
    use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
    use std::path::Path;
    use std::time::Instant;

    type AlgHandle = *mut c_void;
    type HashHandle = *mut c_void;
    const FILE_FLAG_OPEN_REPARSE_POINT: u32 = 0x0020_0000;
    const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0000_0400;

    // BY_HANDLE_FILE_INFORMATION uses only DWORDs (FILETIME is two DWORDs).
    // This avoids the unstable Windows MetadataExt::number_of_links API.
    #[repr(C)]
    struct FileInformation {
        attributes: u32,
        creation_time: [u32; 2],
        access_time: [u32; 2],
        write_time: [u32; 2],
        volume_serial: u32,
        size_high: u32,
        size_low: u32,
        links: u32,
        index_high: u32,
        index_low: u32,
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn GetFileInformationByHandle(file: *mut c_void, info: *mut FileInformation) -> i32;
    }

    #[link(name = "bcrypt")]
    extern "system" {
        fn BCryptOpenAlgorithmProvider(
            algorithm: *mut AlgHandle,
            algorithm_id: *const u16,
            implementation: *const u16,
            flags: u32,
        ) -> i32;
        fn BCryptCloseAlgorithmProvider(algorithm: AlgHandle, flags: u32) -> i32;
        fn BCryptGetProperty(
            object: AlgHandle,
            property: *const u16,
            output: *mut u8,
            output_len: u32,
            result_len: *mut u32,
            flags: u32,
        ) -> i32;
        fn BCryptCreateHash(
            algorithm: AlgHandle,
            hash: *mut HashHandle,
            hash_object: *mut u8,
            hash_object_len: u32,
            secret: *mut u8,
            secret_len: u32,
            flags: u32,
        ) -> i32;
        fn BCryptHashData(hash: HashHandle, input: *mut u8, input_len: u32, flags: u32) -> i32;
        fn BCryptFinishHash(hash: HashHandle, output: *mut u8, output_len: u32, flags: u32) -> i32;
        fn BCryptDestroyHash(hash: HashHandle) -> i32;
    }

    pub struct Provider {
        handle: AlgHandle,
        object_len: usize,
        spare_object: Vec<u8>,
    }

    impl Provider {
        pub fn new() -> io::Result<Self> {
            let mut handle: AlgHandle = std::ptr::null_mut();
            let algorithm: Vec<u16> = "SHA256\0".encode_utf16().collect();
            let status = unsafe {
                BCryptOpenAlgorithmProvider(&mut handle, algorithm.as_ptr(), std::ptr::null(), 0)
            };
            check_status(status, "BCryptOpenAlgorithmProvider")?;

            let property: Vec<u16> = "ObjectLength\0".encode_utf16().collect();
            let mut object_len: u32 = 0;
            let mut returned: u32 = 0;
            let status = unsafe {
                BCryptGetProperty(
                    handle,
                    property.as_ptr(),
                    &mut object_len as *mut u32 as *mut u8,
                    std::mem::size_of::<u32>() as u32,
                    &mut returned,
                    0,
                )
            };
            if let Err(error) = check_status(status, "BCryptGetProperty(ObjectLength)") {
                unsafe { BCryptCloseAlgorithmProvider(handle, 0) };
                return Err(error);
            }
            if returned < std::mem::size_of::<u32>() as u32 || object_len == 0 {
                unsafe { BCryptCloseAlgorithmProvider(handle, 0) };
                return Err(io::Error::new(io::ErrorKind::Other, "invalid CNG hash object size"));
            }
            Ok(Self { handle, object_len: object_len as usize, spare_object: Vec::new() })
        }

        fn new_hash(&mut self) -> io::Result<HashState> {
            // Reuse only storage recovered after successful Finish + Destroy.
            // A fresh CNG handle is still created for every independent digest.
            let mut object = std::mem::take(&mut self.spare_object);
            if object.len() == self.object_len {
                object.fill(0);
            } else {
                object.resize(self.object_len, 0);
            }
            let mut handle: HashHandle = std::ptr::null_mut();
            let status = unsafe {
                BCryptCreateHash(
                    self.handle,
                    &mut handle,
                    object.as_mut_ptr(),
                    object.len() as u32,
                    std::ptr::null_mut(),
                    0,
                    0,
                )
            };
            check_status(status, "BCryptCreateHash")?;
            Ok(HashState { handle, object })
        }

        fn finish_hash(&mut self, mut hash: HashState) -> io::Result<[u8; 32]> {
            let digest = hash.finish()?;
            self.spare_object = std::mem::take(&mut hash.object);
            Ok(digest)
        }

        pub fn partial(&mut self, path: &str, expected_size: u64, buffer: &mut [u8]) -> io::Result<Option<[u8; 32]>> {
            let (mut file, stamp) = match open_verified(path, expected_size) {
                Ok(value) => value,
                Err(_) => return Ok(None),
            };
            let mut hash = self.new_hash()?;
            let take = expected_size.min(PARTIAL_CHUNK as u64) as usize;
            if file.read_exact(&mut buffer[..take]).is_err() {
                return Ok(None);
            }
            hash.update(&buffer[..take])?;
            if expected_size > PARTIAL_CHUNK as u64 {
                if file.seek(SeekFrom::Start(expected_size - PARTIAL_CHUNK as u64)).is_err() {
                    return Ok(None);
                }
                if file.read_exact(&mut buffer[..PARTIAL_CHUNK]).is_err() {
                    return Ok(None);
                }
                hash.update(&buffer[..PARTIAL_CHUNK])?;
            }
            if !unchanged(&file, expected_size, stamp) {
                return Ok(None);
            }
            hash.update(expected_size.to_string().as_bytes())?;
            Ok(Some(self.finish_hash(hash)?))
        }

        pub fn full(
            &mut self,
            path: &str,
            expected_size: u64,
            buffer: &mut [u8],
            report: &mut dyn FnMut(f64) -> io::Result<()>,
        ) -> io::Result<Option<[u8; 32]>> {
            let (mut file, stamp) = match open_verified(path, expected_size) {
                Ok(value) => value,
                Err(_) => return Ok(None),
            };
            let mut hash = self.new_hash()?;
            let mut total = 0u64;
            let mut last_report = Instant::now();
            loop {
                let read = match file.read(buffer) {
                    Ok(read) => read,
                    Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                    Err(_) => return Ok(None),
                };
                if read == 0 {
                    break;
                }
                total = total.saturating_add(read as u64);
                if total > expected_size {
                    return Ok(None);
                }
                hash.update(&buffer[..read])?;
                if last_report.elapsed() >= Duration::from_millis(250) {
                    let fraction = if expected_size == 0 { 1.0 } else { total as f64 / expected_size as f64 };
                    report(fraction.min(1.0))?;
                    last_report = Instant::now();
                }
            }
            if total != expected_size || !unchanged(&file, expected_size, stamp) {
                return Ok(None);
            }
            Ok(Some(self.finish_hash(hash)?))
        }
    }

    impl Drop for Provider {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                unsafe { BCryptCloseAlgorithmProvider(self.handle, 0) };
                self.handle = std::ptr::null_mut();
            }
        }
    }

    struct HashState {
        handle: HashHandle,
        object: Vec<u8>,
    }

    impl HashState {
        fn update(&mut self, bytes: &[u8]) -> io::Result<()> {
            if bytes.is_empty() {
                return Ok(());
            }
            let status = unsafe {
                BCryptHashData(self.handle, bytes.as_ptr() as *mut u8, bytes.len() as u32, 0)
            };
            check_status(status, "BCryptHashData")
        }

        fn finish(&mut self) -> io::Result<[u8; 32]> {
            let mut digest = [0u8; 32];
            let status = unsafe { BCryptFinishHash(self.handle, digest.as_mut_ptr(), 32, 0) };
            check_status(status, "BCryptFinishHash")?;
            let status = unsafe { BCryptDestroyHash(self.handle) };
            if status < 0 {
                // Exit before Rust can free CNG's potentially live storage.
                std::process::exit(1);
            }
            self.handle = std::ptr::null_mut();
            Ok(digest)
        }
    }

    impl Drop for HashState {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                let status = unsafe { BCryptDestroyHash(self.handle) };
                // A failed destruction must not free backing memory still
                // potentially referenced by CNG. The helper is process-scoped.
                if status < 0 {
                    std::process::exit(1);
                }
                self.handle = std::ptr::null_mut();
            }
        }
    }

    fn open_verified(path: &str, expected_size: u64) -> io::Result<(File, u64)> {
        let mut options = OpenOptions::new();
        options.read(true).custom_flags(FILE_FLAG_OPEN_REPARSE_POINT);
        let file = options.open(Path::new(path))?;
        let metadata = file.metadata()?;
        if !metadata.is_file()
            || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0
            || link_count(&file)? != 1
            || metadata.len() != expected_size
        {
            return Err(io::Error::new(io::ErrorKind::PermissionDenied, "file identity changed"));
        }
        Ok((file, metadata.last_write_time()))
    }

    fn link_count(file: &File) -> io::Result<u32> {
        let mut info = std::mem::MaybeUninit::<FileInformation>::uninit();
        let success = unsafe { GetFileInformationByHandle(file.as_raw_handle(), info.as_mut_ptr()) };
        if success == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(unsafe { info.assume_init() }.links)
    }

    fn unchanged(file: &File, expected_size: u64, stamp: u64) -> bool {
        file.metadata().map_or(false, |metadata| {
            metadata.is_file()
                && metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT == 0
                && metadata.len() == expected_size
                && metadata.last_write_time() == stamp
        }) && link_count(file).ok() == Some(1)
    }

    fn check_status(status: i32, operation: &str) -> io::Result<()> {
        if status >= 0 {
            Ok(())
        } else {
            Err(io::Error::new(
                io::ErrorKind::Other,
                format!("{operation} failed with NTSTATUS 0x{:08x}", status as u32),
            ))
        }
    }
}

#[cfg(not(windows))]
mod sha256 {
    use std::io;

    pub struct Provider;

    impl Provider {
        pub fn new() -> io::Result<Self> {
            Err(io::Error::new(io::ErrorKind::Unsupported, "Windows CNG is required"))
        }

        pub fn partial(&mut self, _path: &str, _size: u64, _buffer: &mut [u8]) -> io::Result<Option<[u8; 32]>> {
            unreachable!()
        }

        pub fn full(
            &mut self,
            _path: &str,
            _size: u64,
            _buffer: &mut [u8],
            _report: &mut dyn FnMut(f64) -> io::Result<()>,
        ) -> io::Result<Option<[u8; 32]>> {
            unreachable!()
        }
    }
}
