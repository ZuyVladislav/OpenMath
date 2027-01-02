use std::cell::RefCell;
use std::f64::consts::PI;
use std::sync::Arc;

use num_complex::Complex64;
use rustfft::{Fft, FftPlanner};
use serde::{Deserialize, Serialize};

use crate::NumError;

thread_local! {
    static PLANNER: RefCell<FftPlanner<f64>> = RefCell::new(FftPlanner::<f64>::new());
}

fn plan_forward(len: usize) -> Arc<dyn Fft<f64>> {
    PLANNER.with(|p| p.borrow_mut().plan_fft_forward(len))
}

fn plan_inverse(len: usize) -> Arc<dyn Fft<f64>> {
    PLANNER.with(|p| p.borrow_mut().plan_fft_inverse(len))
}

/// Convolution output mode matching `numpy.convolve` / `scipy.signal.convolve`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ConvolveMode {
    Full,
    Same,
    Valid,
}

impl ConvolveMode {
    pub fn parse(s: &str) -> Result<Self, NumError> {
        match s.trim().to_ascii_lowercase().as_str() {
            "" | "full" => Ok(Self::Full),
            "same" => Ok(Self::Same),
            "valid" => Ok(Self::Valid),
            other => Err(NumError::InvalidInput(format!(
                "Unknown convolve mode '{other}' (expected 'full', 'same', or 'valid')"
            ))),
        }
    }
}

/// 1D complex forward FFT of arbitrary length `N` (Radix-N / Rader / Bluestein via `rustfft`).
pub fn fft(input: &[Complex64]) -> Result<Vec<Complex64>, NumError> {
    if input.is_empty() {
        return Err(NumError::InvalidInput("fft input must be non-empty".to_owned()));
    }
    let mut buf = input.to_vec();
    let plan = plan_forward(buf.len());
    plan.process(&mut buf);
    Ok(buf)
}

/// 1D complex inverse FFT of arbitrary length `N` (normalized by `1/N`, matching `scipy.fft.ifft`).
pub fn ifft(input: &[Complex64]) -> Result<Vec<Complex64>, NumError> {
    if input.is_empty() {
        return Err(NumError::InvalidInput("ifft input must be non-empty".to_owned()));
    }
    let mut buf = input.to_vec();
    let n = buf.len();
    let plan = plan_inverse(n);
    plan.process(&mut buf);
    let inv_n = 1.0 / (n as f64);
    for v in &mut buf {
        *v *= inv_n;
    }
    Ok(buf)
}

/// 1D real-to-complex FFT returning the non-redundant `N/2 + 1` bins (matching `scipy.fft.rfft`).
pub fn rfft(input: &[f64]) -> Result<Vec<Complex64>, NumError> {
    if input.is_empty() {
        return Err(NumError::InvalidInput("rfft input must be non-empty".to_owned()));
    }
    let c_in: Vec<Complex64> = input.iter().map(|&v| Complex64::new(v, 0.0)).collect();
    let full = fft(&c_in)?;
    let out_len = input.len() / 2 + 1;
    Ok(full[..out_len].to_vec())
}

/// 1D complex-to-real inverse FFT matching `scipy.fft.irfft(input, n)`.
pub fn irfft(input: &[Complex64], n: Option<usize>) -> Result<Vec<f64>, NumError> {
    if input.is_empty() {
        return Err(NumError::InvalidInput("irfft input must be non-empty".to_owned()));
    }
    let out_n = match n {
        Some(len) => {
            if len == 0 {
                return Err(NumError::InvalidInput("irfft target length n must be > 0".to_owned()));
            }
            len
        }
        None => {
            if input.len() == 1 {
                1
            } else {
                2 * (input.len() - 1)
            }
        }
    };
    let mut full = vec![Complex64::new(0.0, 0.0); out_n];
    let half = out_n / 2 + 1;
    let copy_len = half.min(input.len());
    full[..copy_len].copy_from_slice(&input[..copy_len]);
    // Enforce real DC (and Nyquist for even n)
    full[0] = Complex64::new(full[0].re, 0.0);
    if out_n.is_multiple_of(2) && half - 1 < full.len() {
        full[half - 1] = Complex64::new(full[half - 1].re, 0.0);
    }
    // Hermitian symmetry for negative frequencies
    for k in 1..half {
        let mirror = out_n - k;
        if mirror < out_n && mirror != k {
            full[mirror] = full[k].conj();
        }
    }
    let time = ifft(&full)?;
    Ok(time.into_iter().map(|c| c.re).collect())
}

/// 2D forward complex FFT on a row-major `rows x cols` grid (matching `scipy.fft.fft2`).
pub fn fft2(data: &[Complex64], rows: usize, cols: usize) -> Result<Vec<Complex64>, NumError> {
    if rows == 0 || cols == 0 || data.len() != rows * cols {
        return Err(NumError::InvalidInput(format!(
            "fft2 data length {} does not match {}x{}",
            data.len(),
            rows,
            cols
        )));
    }
    let row_fft = plan_forward(cols);
    let col_fft = plan_forward(rows);

    let mut buf = data.to_vec();
    for r in 0..rows {
        row_fft.process(&mut buf[r * cols..(r + 1) * cols]);
    }
    let mut col_buf = vec![Complex64::new(0.0, 0.0); rows];
    for c in 0..cols {
        for r in 0..rows {
            col_buf[r] = buf[r * cols + c];
        }
        col_fft.process(&mut col_buf);
        for r in 0..rows {
            buf[r * cols + c] = col_buf[r];
        }
    }
    Ok(buf)
}

/// 2D inverse complex FFT on a row-major `rows x cols` grid (normalized by `1/(rows*cols)`).
pub fn ifft2(data: &[Complex64], rows: usize, cols: usize) -> Result<Vec<Complex64>, NumError> {
    if rows == 0 || cols == 0 || data.len() != rows * cols {
        return Err(NumError::InvalidInput(format!(
            "ifft2 data length {} does not match {}x{}",
            data.len(),
            rows,
            cols
        )));
    }
    let row_ifft = plan_inverse(cols);
    let col_ifft = plan_inverse(rows);

    let mut buf = data.to_vec();
    for r in 0..rows {
        row_ifft.process(&mut buf[r * cols..(r + 1) * cols]);
    }
    let mut col_buf = vec![Complex64::new(0.0, 0.0); rows];
    let scale = 1.0 / ((rows * cols) as f64);
    for c in 0..cols {
        for r in 0..rows {
            col_buf[r] = buf[r * cols + c];
        }
        col_ifft.process(&mut col_buf);
        for r in 0..rows {
            buf[r * cols + c] = col_buf[r] * scale;
        }
    }
    Ok(buf)
}

/// Discrete Cosine Transform Type-II (`O(N log N)` via Makhoul permutation + FFT).
/// Matches `scipy.fft.dct(x, type=2, norm="ortho" if ortho else None)`.
pub fn dct(input: &[f64], ortho: bool) -> Result<Vec<f64>, NumError> {
    if input.is_empty() {
        return Err(NumError::InvalidInput("dct input must be non-empty".to_owned()));
    }
    let n = input.len();
    let mut reordered = vec![Complex64::new(0.0, 0.0); n];
    let half = n.div_ceil(2);
    for k in 0..half {
        reordered[k] = Complex64::new(input[2 * k], 0.0);
    }
    for k in 0..(n / 2) {
        reordered[n - 1 - k] = Complex64::new(input[2 * k + 1], 0.0);
    }
    let spectrum = fft(&reordered)?;
    let nf = n as f64;
    let mut out = Vec::with_capacity(n);
    for (k, &sk) in spectrum.iter().enumerate() {
        let angle = -PI * (k as f64) / (2.0 * nf);
        let twiddle = Complex64::new(angle.cos(), angle.sin());
        let mut val = 2.0 * (sk * twiddle).re;
        if ortho {
            val *= if k == 0 {
                (1.0 / (4.0 * nf)).sqrt()
            } else {
                (1.0 / (2.0 * nf)).sqrt()
            };
        }
        out.push(val);
    }
    Ok(out)
}

/// Inverse Discrete Cosine Transform Type-II (i.e. scaled DCT-III, `O(N log N)`).
/// Matches `scipy.fft.idct(x, type=2, norm="ortho" if ortho else None)`.
pub fn idct(input: &[f64], ortho: bool) -> Result<Vec<f64>, NumError> {
    if input.is_empty() {
        return Err(NumError::InvalidInput("idct input must be non-empty".to_owned()));
    }
    let n = input.len();
    let nf = n as f64;
    // Construct Hermitian-symmetric spectrum corresponding to Makhoul permutation
    let mut spec = vec![Complex64::new(0.0, 0.0); n];
    for (k, &xk) in input.iter().enumerate() {
        let coeff = if ortho {
            if k == 0 {
                xk * (nf).sqrt()
            } else {
                xk * (2.0 * nf).sqrt()
            }
        } else if k == 0 {
            0.5 * xk
        } else {
            xk
        };
        let angle = PI * (k as f64) / (2.0 * nf);
        let twiddle = Complex64::new(angle.cos(), angle.sin());
        spec[k] = twiddle * coeff;
    }
    // Note: Makhoul inverse uses real part of inverse FFT of the one-sided spectrum:
    // y[m] = Re( (1/N) * sum_{k=0}^{N-1} spec[k] * exp(+i 2 pi m k / N) )
    // Wait: for k > 0, DCT-III has cos(pi*(2m+1)*k/(2N)) = Re(exp(i*pi*k/(2N)) * exp(i*2*pi*m*k/N))
    // so taking Re(ifft(spec)) directly gives the exact permuted output!
    let plan = plan_inverse(n);
    plan.process(&mut spec);
    let scale = 1.0 / nf;
    let mut out = vec![0.0_f64; n];
    let half = n.div_ceil(2);
    for k in 0..half {
        out[2 * k] = spec[k].re * scale;
    }
    for k in 0..(n / 2) {
        out[2 * k + 1] = spec[n - 1 - k].re * scale;
    }
    Ok(out)
}

/// 1D discrete linear convolution of `a` and `b` (`full`, `same`, or `valid`),
/// automatically switching from direct `O(N*M)` to FFT `O((N+M) log(N+M))` for large inputs.
pub fn convolve(a: &[f64], b: &[f64], mode: ConvolveMode) -> Result<Vec<f64>, NumError> {
    if a.is_empty() || b.is_empty() {
        return Err(NumError::InvalidInput(
            "convolve inputs must be non-empty".to_owned(),
        ));
    }
    let na = a.len();
    let nb = b.len();
    let full_len = na + nb - 1;

    let full = if na * nb <= 4096 {
        let mut out = vec![0.0_f64; full_len];
        for (i, &ai) in a.iter().enumerate() {
            for (j, &bj) in b.iter().enumerate() {
                out[i + j] += ai * bj;
            }
        }
        out
    } else {
        let fft_len = full_len.next_power_of_two();
        let mut fa = vec![Complex64::new(0.0, 0.0); fft_len];
        let mut fb = vec![Complex64::new(0.0, 0.0); fft_len];
        for (i, &v) in a.iter().enumerate() {
            fa[i] = Complex64::new(v, 0.0);
        }
        for (i, &v) in b.iter().enumerate() {
            fb[i] = Complex64::new(v, 0.0);
        }
        let sa = fft(&fa)?;
        let sb = fft(&fb)?;
        let prod: Vec<Complex64> = sa.into_iter().zip(sb).map(|(x, y)| x * y).collect();
        let conv = ifft(&prod)?;
        conv[..full_len].iter().map(|c| c.re).collect()
    };

    match mode {
        ConvolveMode::Full => Ok(full),
        ConvolveMode::Same => {
            let target = na.max(nb);
            let start = (full_len - target) / 2;
            Ok(full[start..start + target].to_vec())
        }
        ConvolveMode::Valid => {
            let min_n = na.min(nb);
            let max_n = na.max(nb);
            let start = min_n - 1;
            let len = max_n - min_n + 1;
            Ok(full[start..start + len].to_vec())
        }
    }
}
